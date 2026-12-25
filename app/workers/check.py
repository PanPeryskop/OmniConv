import json
import logging
import sys
import time
import warnings
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
EVERY = 0.3


def send(event, **values):
    print(json.dumps({'event': event, **values}), flush=True)


def reporter():
    last = [0.0]

    def report(share):
        now = time.monotonic()
        if now - last[0] > EVERY:
            last[0] = now
            send('progress', share=share)
    return report


def main():
    warnings.filterwarnings('ignore')
    from app.services import sending
    from app.utils.exceptions import CodedError
    logging.disable(logging.CRITICAL)
    task = json.loads(sys.stdin.readline())
    source, password = task['source'], task.get('password') or None
    try:
        if task['work'] == 'look':
            send('checked', result=sending.examine(source, password, reporter()))
        elif task['work'] == 'texts':
            Path(task['target']).write_text(json.dumps(sending.texts_of(source, password)), encoding='utf-8')
            send('read', result=True)
        else:
            send('cleaned', result=sending.clean(source, task['target'], task['chosen'], password, reporter()))
    except CodedError as error:
        send('failed', code=error.code, details=error.details)
    except MemoryError:
        send('failed', code='err_check_too_large', details={})
    except Exception as error:
        print(f'{type(error).__name__}: {error}', file=sys.stderr)
        send('failed', code='err_check_failed', details={})
    send('done')


if __name__ == '__main__':
    main()
