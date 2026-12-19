import base64
import json
import mmap
import os
import struct
import sys
from pathlib import Path

HALF = {'F32': 'float32', 'F16': 'float16'}


def send(**values):
    print(json.dumps(values), flush=True)


def add_cuda_folders():
    if sys.platform != 'win32':
        return
    for folder in Path(sys.prefix, 'Lib', 'site-packages', 'nvidia').glob('*/bin'):
        os.add_dll_directory(str(folder))
        os.environ['PATH'] = f'{folder}{os.pathsep}{os.environ["PATH"]}'


class Weights:
    def __init__(self, path):
        with open(path, 'rb') as handle:
            size = struct.unpack('<Q', handle.read(8))[0]
            self.tensors = json.loads(handle.read(size))
            self.data = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
        self.start = 8 + size

    def get(self, name):
        import numpy
        tensor = self.tensors[name]
        kind = numpy.dtype(HALF[tensor['dtype']])
        first, last = tensor['data_offsets']
        return numpy.frombuffer(self.data, kind, (last - first) // kind.itemsize, self.start + first).reshape(tensor['shape']).astype(numpy.float16)


def convert(source, target):
    import numpy
    from ctranslate2.converters import utils
    from ctranslate2.specs import common_spec, transformer_spec
    config = json.loads(Path(source, 'config.json').read_text(encoding='utf-8'))
    weights = Weights(Path(source, 'model.safetensors'))
    ranks = 'classifier.dense.weight' in weights.tensors
    prefix = 'roberta.' if ranks else ''
    encoder = transformer_spec.TransformerEncoderSpec(
        config['num_hidden_layers'], config['num_attention_heads'], pre_norm=False, activation=common_spec.Activation.GELU,
        layernorm_embedding=True, num_source_embeddings=2, embeddings_merge=common_spec.EmbeddingsMerge.ADD,
    )
    encoder.scale_embeddings = False
    model = transformer_spec.TransformerEncoderModelSpec(encoder, pooling_layer=ranks, pooling_activation=common_spec.Activation.Tanh)

    def linear(spec, name):
        spec.weight, spec.bias = weights.get(f'{name}.weight'), weights.get(f'{name}.bias')

    def normalization(spec, name):
        spec.gamma, spec.beta = weights.get(f'{name}.weight'), weights.get(f'{name}.bias')

    encoder.embeddings[0].weight = weights.get(f'{prefix}embeddings.word_embeddings.weight')
    encoder.embeddings[1].weight = weights.get(f'{prefix}embeddings.token_type_embeddings.weight')
    encoder.position_encodings.encodings = weights.get(f'{prefix}embeddings.position_embeddings.weight')[config['pad_token_id'] + 1:]
    normalization(encoder.layernorm_embedding, f'{prefix}embeddings.LayerNorm')
    for number, layer in enumerate(encoder.layer):
        name = f'{prefix}encoder.layer.{number}'
        parts = [common_spec.LinearSpec() for _ in range(3)]
        for part, kind in zip(parts, ('query', 'key', 'value')):
            linear(part, f'{name}.attention.self.{kind}')
        utils.fuse_linear(layer.self_attention.linear[0], parts)
        linear(layer.self_attention.linear[1], f'{name}.attention.output.dense')
        normalization(layer.self_attention.layer_norm, f'{name}.attention.output.LayerNorm')
        linear(layer.ffn.linear_0, f'{name}.intermediate.dense')
        linear(layer.ffn.linear_1, f'{name}.output.dense')
        normalization(layer.ffn.layer_norm, f'{name}.output.LayerNorm')
    if ranks:
        linear(model.pooler_dense, 'classifier.dense')
        numpy.savez(Path(target, 'head.npz'), weight=weights.get('classifier.out_proj.weight').astype(numpy.float32), bias=weights.get('classifier.out_proj.bias').astype(numpy.float32))
    model.register_vocabulary([str(number) for number in range(config['vocab_size'])])
    model.config.layer_norm_epsilon = config['layer_norm_eps']
    model.validate()
    model.save(str(target))


class Encoder:
    def __init__(self, folder, limit, device, compute, batch_tokens):
        import ctranslate2
        import numpy
        from tokenizers import Tokenizer
        self.ct, self.np, self.batch_tokens = ctranslate2, numpy, batch_tokens
        self.tokenizer = Tokenizer.from_file(str(Path(folder, 'tokenizer.json')))
        self.tokenizer.no_padding()
        self.tokenizer.enable_truncation(limit)
        self.model = ctranslate2.Encoder(str(folder), device=device, compute_type=compute, intra_threads=max(4, (os.cpu_count() or 8) // 2))
        head = Path(folder, 'head.npz')
        self.head = dict(numpy.load(head)) if head.is_file() else None

    def first_tokens(self, inputs):
        tokens = [item.ids for item in self.tokenizer.encode_batch(inputs)]
        order = sorted(range(len(tokens)), key=lambda number: -len(tokens[number]))
        found, start = [None] * len(tokens), 0
        while start < len(order):
            size = max(1, self.batch_tokens // len(tokens[order[start]]))
            part = order[start:start + size]
            start += size
            output = self.model.forward_batch([tokens[number] for number in part], token_type_ids=[[0] * len(tokens[number]) for number in part])
            state = output.last_hidden_state if self.head is None else output.pooler_output
            values = self.np.array(state.to(self.ct.DataType.float32).to_device(self.ct.Device.cpu))
            for number, value in zip(part, values if values.ndim == 2 else values[:, 0]):
                found[number] = value.copy()
        return self.np.stack(found)

    def vectors(self, texts):
        found = self.first_tokens(texts)
        return (found / self.np.linalg.norm(found, axis=1, keepdims=True)).astype(self.np.float16)

    def scores(self, pairs):
        return (self.first_tokens(pairs) @ self.head['weight'].T + self.head['bias'])[:, 0]


def serve(setup):
    encoders = {}
    for name, part in setup['models'].items():
        try:
            encoders[name] = Encoder(folder=part['folder'], limit=part['limit'], device=setup['device'], compute=setup['compute'], batch_tokens=setup['batch_tokens'])
        except Exception as error:
            send(event='failed', model=name, message=f'{type(error).__name__}: {error}'[:300])
            sys.exit(1)
    send(event='ready')
    for line in sys.stdin:
        task = json.loads(line)
        try:
            if task['kind'] == 'rank':
                scores = encoders['rank'].scores([(task['question'], text) for text in task['texts']])
                send(event='done', scores=[round(float(score), 4) for score in scores])
            else:
                found = encoders['embed'].vectors(task['texts'])
                send(event='done', size=found.shape[1], vectors=base64.b64encode(found.tobytes()).decode())
        except Exception as error:
            send(event='error', message=f'{type(error).__name__}: {error}'[:300])


def main():
    task = json.loads(sys.stdin.readline())
    try:
        if task['task'] == 'convert':
            convert(task['source'], task['target'])
            send(event='done')
        else:
            add_cuda_folders()
            serve(task)
    except Exception as error:
        send(event='failed', message=f'{type(error).__name__}: {error}'[:300])
        sys.exit(1)


main()
