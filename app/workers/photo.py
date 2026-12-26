import json
import logging
import sys
import warnings
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


def send(event, **values):
    print(json.dumps({'event': event, **values}), flush=True)


def main():
    warnings.filterwarnings('ignore')
    from app.services.photo.work import WORKS
    from app.utils.exceptions import CodedError, ConversionError
    logging.disable(logging.CRITICAL)
    task = json.loads(sys.stdin.readline())
    try:
        send('made', result=WORKS[task['work']](task, lambda share: send('progress', share=share)))
    except CodedError as error:
        send('failed', code=error.code, details=error.details)
    except MemoryError:
        send('failed', code='err_photo_memory', details={})
    except Exception as error:
        print(f'{type(error).__name__}: {error}', file=sys.stderr)
        code = getattr(error, 'code', None) if isinstance(error, ConversionError) else 'err_image_damaged' if isinstance(error, (OSError, SyntaxError)) else None
        send('failed', code=code or 'err_photo_failed', details={})
    send('done')


if __name__ == '__main__':
    main()
