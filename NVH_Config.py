# ==============================================================================
# NVH_Config.py — called ONCE in TestStand Setup group
# ==============================================================================
# TestStand step:
#   Module    : NVH_Config.py
#   Namespace : NVH_Config
#   Function  : write_config
#   Parameters:
#     motor_pn       = StationGlobals.MotorPN
#     motor_sn       = StationGlobals.MotorSerialNumber
#     overspeed      = StationGlobals.OverSpeedLimit
#     wmec_short     = StationGlobals.wMecShort
#     wmec_open      = StationGlobals.wMecOpen
# ==============================================================================

from pathlib import Path
from datetime import datetime
import json

_COMM = Path(r'C:\Users\mohammed.albunde\recordings\_nvh_comm')

def write_config(motor_pn='Motor', motor_sn='0000',
                 overspeed=12000.0, wmec_short=3000.0, wmec_open=1000.0):
    _COMM.mkdir(parents=True, exist_ok=True)
    cfg = {
        'motor_pn'    : str(motor_pn),
        'motor_sn'    : str(motor_sn),
        'overspeed'   : float(overspeed),
        'wmec_short'  : float(wmec_short),
        'wmec_open'   : float(wmec_open),
        'test_date'   : datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        'timestamp'   : datetime.now().strftime('%Y%m%d_%H%M%S'),
    }
    (_COMM / 'config.json').write_text(json.dumps(cfg, indent=2))
    print(f'NVH_Config written: {cfg}')
