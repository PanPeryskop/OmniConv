class SpeechSound extends AudioWorkletProcessor {
    constructor() {
        super();
        this.step = sampleRate / 16000;
        this.sum = 0;
        this.count = 0;
        this.next = this.step;
        this.seen = 0;
        this.block = [];
    }

    process(inputs) {
        const channels = inputs[0];
        if (!channels.length) return true;
        for (let index = 0; index < channels[0].length; index += 1) {
            let value = 0;
            for (const channel of channels) value += channel[index];
            this.sum += value / channels.length;
            this.count += 1;
            this.seen += 1;
            if (this.seen >= this.next) {
                this.block.push(Math.max(-1, Math.min(1, this.sum / this.count)) * 32767);
                this.sum = 0;
                this.count = 0;
                this.next += this.step;
            }
        }
        if (this.block.length >= 3200) {
            const sound = Int16Array.from(this.block);
            this.block = [];
            this.port.postMessage(sound.buffer, [sound.buffer]);
        }
        return true;
    }
}

registerProcessor('speech-sound', SpeechSound);
