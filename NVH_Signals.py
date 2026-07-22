# ==============================================================================
# NVH_Signals.py — called EVERY loop iteration in TestStand
# ==============================================================================
# TestStand step:
#   Module    : NVH_Signals.py
#   Namespace : NVH_Signals
#   Function  : write_signals
#   Parameters:
#     speed_rpm   = StationGlobals.MotorSpeedRpm
#     i_phase_rms = StationGlobals.I_Phase_RMS
#     temp_coil   = StationGlobals.Temp_Phase_Coil
#     speed_rate  = StationGlobals.MotorSpeedRate
#     wmec_open   = StationGlobals.wMecOpen
#     wmec_short  = StationGlobals.wMecShort
# ==============================================================================

#Used to retrieve data from TestStand

from pathlib import Path

_COMM = Path(r'C:\Users\mohammed.albunde\recordings\_nvh_comm')

def write_signals(speed_rpm=0.0, i_phase_rms=0.0, temp_coil=0.0,
                  speed_rate=0.0, wmec_open=0.0, wmec_short=0.0):
    try:
        (_COMM / 'rpm.txt').write_text(str(float(speed_rpm)))
        (_COMM / 'i_phase.txt').write_text(str(float(i_phase_rms)))
        (_COMM / 'temp_coil.txt').write_text(str(float(temp_coil)))
        (_COMM / 'speed_rate.txt').write_text(str(float(speed_rate)))
        (_COMM / 'wmec_open.txt').write_text(str(float(wmec_open)))
        (_COMM / 'wmec_short.txt').write_text(str(float(wmec_short)))
    except Exception as e:
        print(f'NVH_Signals error: {e}')
