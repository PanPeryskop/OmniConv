import json
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


def send(event, **values):
    print(json.dumps({'event': event, **values}), flush=True)


def main():
    from app.services.repair import repair
    from app.utils.exceptions import CodedError
    logging.disable(logging.CRITICAL)
    task = json.loads(sys.stdin.readline())
    told = [0]

    def report(share):
        if share >= told[0] + 0.01:
            told[0] = share
            send('progress', share=share)
        return False

    try:
        extension, notes, changed = repair(task['source'], task['target'], task['extension'], task['title'], samples=task.get('samples', ()), report=report)
        send('repaired', extension=extension, notes=notes, changed=changed)
    except CodedError as error:
        send('failed', code=error.code, details=error.details)
    except MemoryError:
        send('failed', code='err_repair_too_large', details={})
    except Exception as error:
        print(f'{type(error).__name__}: {error}', file=sys.stderr)
        send('failed', code='err_repair_nothing', details={})
    send('done')


if __name__ == '__main__':
    main()
