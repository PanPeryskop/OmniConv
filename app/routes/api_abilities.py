import os

from flask import Blueprint

from ..services import abilities, machine
from ..services.settings import settings
from ..utils.local import is_local_request, local_only
from .api_common import api_response

abilities_bp = Blueprint('abilities', __name__)


def described():
    local, computer = is_local_request(), machine.now()
    found = {
        'abilities': [abilities.for_client(abilities.choose(name, computer), local) for name in abilities.ABILITIES],
        'level': settings.get('machine_level', 'auto'),
        'level_now': abilities.level_now(computer),
        'low_memory': computer.low_memory,
    }
    if local:
        found['fixed_model'] = os.environ.get('LLM_MODEL') or None
        found['computer'] = {
            'card': computer.card and {'name': computer.card.name, 'gb': computer.card_gb},
            'ram_gb': computer.ram_gb, 'ram_free_gb': round(computer.ram_free / 1024, 1), 'office': list(computer.office),
        }
    return found


@abilities_bp.route('/abilities', methods=['GET'])
def list_abilities():
    return api_response(data=described())


@abilities_bp.route('/abilities/refresh', methods=['POST'])
@local_only
def refresh_abilities():
    machine.look_again()
    return api_response(data=described())


@abilities_bp.route('/abilities/start-lm', methods=['POST'])
@local_only
def start_lm():
    if not machine.start_lm_studio():
        return api_response(error={'type': 'CodedError', 'code': 'err_lm_start', 'message': 'LM Studio did not start'}, success=False), 503
    return api_response(data=described())
