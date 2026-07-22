# ==============================================================================
# NVH_Main.py — TestStand Integration
# ==============================================================================
#
# TESTSTAND SEQUENCE:
#   Setup:
#     1. NVH_Config.py → write_config(motor_pn, motor_sn,
#                                      overspeed, wmec_short, wmec_open)
#     2. NVH_Main.py  → start_recording(save_folder)
#
#   Loop (every 0.5s):
#     NVH_Signals.py → write_signals(speed_rpm, i_phase_rms, temp_coil,
#                                     speed_rate, wmec_open, wmec_short)
#
#   Cleanup:
#     NVH_Main.py → stop_recording(wait_seconds=5)
#
# REGIONS:
#   1 — Ramp Up    : 0 RPM → OverSpeed
#   2 — OverSpeed  : OverSpeed → wMecShort
#   3 — Short Cct  : wMecShort → wMecOpen
#   4 — FW         : wMecOpen → 0 RPM
#
# OUTPUT (save_folder\{PN}_{SN}_{YYYYMMDD_HHMMSS}\):
#   accel_{PN}_{SN}_{ts}.csv         — raw X,Y,Z (g), Speed_RPM, Region
#   rms_{PN}_{SN}_{ts}.csv           — Time_s, X_g_RMS, Y_g_RMS, Z_g_RMS,
#                                       VX_mms_RMS, VY_mms_RMS, VZ_mms_RMS
#   NVH_Summary_{PN}_{SN}_{ts}.xlsx  — 5 sheets (see below)
# ==============================================================================

import subprocess, sys, time, threading, traceback, csv, json
import numpy as np
from datetime import datetime
from pathlib import Path

try:
    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    XLSX_OK = True
except ImportError:
    XLSX_OK = False

import nidaqmx
from nidaqmx.stream_readers import AnalogMultiChannelReader
from nidaqmx.constants import (AcquisitionType, AccelSensitivityUnits,
                                ExcitationSource, TerminalConfiguration)

# ── Shared files ──────────────────────────────────────────────────────────────
_COMM        = Path(r'C:\Users\mohammed.albunde\recordings\_nvh_comm')
_CFG         = _COMM / 'config.json'
_RPM         = _COMM / 'rpm.txt'
_IPHASE      = _COMM / 'i_phase.txt'
_TEMP        = _COMM / 'temp_coil.txt'
_RATE        = _COMM / 'speed_rate.txt'
_WMEC_OPEN   = _COMM / 'wmec_open.txt'
_WMEC_SHORT  = _COMM / 'wmec_short.txt'
_DATA        = _COMM / 'data.npy'
_CMD         = _COMM / 'cmd.txt'
_REGION      = _COMM / 'region.txt'
_LOG         = _COMM / 'daq_log.txt'

# ── DAQ settings ─────────────────────────────────────────────────────────────
SAMPLE_RATE  = 6_400
ACCEL_RANGE  = 50.0
IEPE_CURRENT = 0.002
MIN_READ     = 64
G_TO_MS2     = 9.81
MS_TO_MMS    = 1000.0
RMS_WIN      = SAMPLE_RATE   # 1-second RMS window

CHANNELS = {
    'X': {'physical': 'cDAQ9189-2043275Mod5/ai0', 'sensitivity': 10.13},
    'Y': {'physical': 'cDAQ9189-2043275Mod5/ai1', 'sensitivity': 10.27},
    'Z': {'physical': 'cDAQ9189-2043275Mod5/ai2', 'sensitivity': 10.30},
}

REGION_NAMES = {
    1: 'Ramp_Up',
    2: 'OverSpeed',
    3: 'Short_Cct',
    4: 'FW',
}

REGION_COLORS = {
    1: '2ecc71',  # green
    2: 'f1c40f',  # yellow
    3: 'e67e22',  # orange
    4: 'e74c3c',  # red
}

# ── State ─────────────────────────────────────────────────────────────────────
_is_running  = False
_cur_rpm     = 0.0
_daq_thread  = None
_gui_process = None

# ==============================================================================
def _log(msg):
    try:
        with open(_LOG, 'a') as f:
            f.write(f'{datetime.now().strftime("%H:%M:%S")} {msg}\n')
    except Exception:
        pass

# ==============================================================================
# REGION DETECTION
# 1=Ramp Up, 2=OverSpeed, 3=Short Cct, 4=FW
# ==============================================================================
def _get_region(rpm, overspeed, wmec_open, prev, t_el, overspeed_start_t):
    tol = overspeed * 0.02   # 2% speed tolerance

    if prev in (None, 1):
        # Ramping up — transition to OverSpeed when speed reaches threshold
        if rpm >= overspeed - tol:
            return 2, t_el  # Enter Region 2, mark start time as current t_el
        return 1, None

    elif prev == 2:
        # At OverSpeed — transition to Short Cct after 80 seconds in Region 2
        if overspeed_start_t is not None and (t_el - overspeed_start_t) >= 80.0:
            return 3, overspeed_start_t
        return 2, overspeed_start_t

    elif prev == 3:
        # Short Cct — transition to FW when speed drops below wMecOpen
        return (4, overspeed_start_t) if rpm <= wmec_open else (3, overspeed_start_t)

    elif prev == 4:
        # FW — stay until zero
        return 4, overspeed_start_t

    return 1, None

# ==============================================================================
# VELOCITY CONVERSION
# ==============================================================================
def _accel_to_vel_mms(accel_g):
    n = len(accel_g)
    F = np.fft.rfft(accel_g * G_TO_MS2)
    f = np.fft.rfftfreq(n, d=1.0 / SAMPLE_RATE)
    f[0] = 1e-10
    V = F / (1j * 2 * np.pi * f)
    V[f < 2.0] = 0
    return np.fft.irfft(V, n=n) * MS_TO_MMS

# ==============================================================================
# ROLLING RMS
# ==============================================================================
def _rolling_rms(signal, win):
    out = np.zeros(len(signal))
    for i in range(len(signal)):
        s = max(0, i - win // 2)
        e = min(len(signal), i + win // 2)
        out[i] = np.sqrt(np.mean(signal[s:e] ** 2))
    return out

# ==============================================================================
# XLSX SUMMARY — 5 sheets
# ==============================================================================
def _make_xlsx(accel_csv, pn, sn, overspeed, wmec_short, wmec_open,
               test_date, save_dir, ts):
    if not XLSX_OK:
        _log('openpyxl missing — skipping xlsx')
        return

    _log('Generating XLSX...')
    try:
        # Load accel CSV
        times, xs, ys, zs, rpms, regs = [], [], [], [], [], []
        with open(accel_csv) as f:
            for row in csv.DictReader(f):
                times.append(float(row['Time_s']))
                xs.append(float(row['X_Axis_g']))
                ys.append(float(row['Y_Axis_g']))
                zs.append(float(row['Z_Axis_g']))
                rpms.append(float(row['Speed_RPM']))
                regs.append(int(row['Region']))

        times = np.array(times); xs = np.array(xs)
        ys = np.array(ys);       zs = np.array(zs)
        rpms  = np.array(rpms);  regs  = np.array(regs)

        # ── 1-second rolling RMS and Peak (same window as GUI display) ────────
        def _fast_rms(sig, win):
            """Rolling RMS using cumulative sum of squares."""
            cs   = np.concatenate([[0.0], np.cumsum(sig.astype(np.float64) ** 2)])
            n    = len(sig)
            out  = np.empty(n)
            half = win // 2
            for i in range(n):
                s = max(0, i - half)
                e = min(n, i + half)
                out[i] = np.sqrt((cs[e] - cs[s]) / (e - s))
            return out

        def _fast_peak(sig, win):
            """Rolling peak (max absolute value) over 1-second window."""
            abs_sig = np.abs(sig)
            n       = len(sig)
            out     = np.empty(n)
            half    = win // 2
            for i in range(n):
                s = max(0, i - half)
                e = min(n, i + half)
                out[i] = float(np.max(abs_sig[s:e]))
            return out

        rms_win  = SAMPLE_RATE  # 1 second
        rms_xs   = _fast_rms(xs,  rms_win)
        rms_ys   = _fast_rms(ys,  rms_win)
        rms_zs   = _fast_rms(zs,  rms_win)
        peak_xs  = _fast_peak(xs, rms_win)
        peak_ys  = _fast_peak(ys, rms_win)
        peak_zs  = _fast_peak(zs, rms_win)

        wb  = openpyxl.Workbook()
        ctr = Alignment(horizontal='center', vertical='center')
        bdr = Border(*[Side(style='thin', color='CCCCCC')] * 4)

        # ── Sheets 1–4: one per region ────────────────────────────────────────
        for r in [1, 2, 3, 4]:
            mask = regs == r
            rname = REGION_NAMES[r]
            color = REGION_COLORS[r]

            ws = wb.active if r == 1 else wb.create_sheet(rname)
            ws.title = rname

            if not np.any(mask):
                ws['A1'] = f'No data for {rname}'
                continue

            t_r  = times[mask]
            x_r  = xs[mask]; y_r = ys[mask]; z_r = zs[mask]
            rpm_r = rpms[mask]

            dur   = float(t_r[-1] - t_r[0])
            max_x = float(np.max(np.abs(x_r)))
            max_y = float(np.max(np.abs(y_r)))
            max_z = float(np.max(np.abs(z_r)))
            rms_x = float(np.sqrt(np.mean(x_r ** 2)))
            rms_y = float(np.sqrt(np.mean(y_r ** 2)))
            rms_z = float(np.sqrt(np.mean(z_r ** 2)))
            rpm_min = float(rpm_r.min())
            rpm_max = float(rpm_r.max())

            # Title row
            ws.merge_cells('A1:H1')
            ws['A1'] = (f'{rname}  |  '
                        f'Speed: {rpm_min:.0f}→{rpm_max:.0f} RPM  |  '
                        f'Duration: {dur:.1f} s')
            ws['A1'].font = Font(bold=True, size=12, color='FFFFFF')
            ws['A1'].fill = PatternFill('solid', fgColor=color)
            ws['A1'].alignment = ctr

            # Summary stats row
            stats_hdrs = ['', 'Max X (g)', 'Max Y (g)', 'Max Z (g)',
                          'RMS X (g)', 'RMS Y (g)', 'RMS Z (g)', 'Duration (s)']
            stats_vals = ['Values',
                          round(max_x, 4), round(max_y, 4), round(max_z, 4),
                          round(rms_x, 4), round(rms_y, 4), round(rms_z, 4),
                          round(dur, 2)]

            for c, h in enumerate(stats_hdrs, 1):
                cell = ws.cell(row=2, column=c, value=h)
                cell.font = Font(bold=True, color='FFFFFF')
                cell.fill = PatternFill('solid', fgColor='1e1e2e')
                cell.alignment = ctr; cell.border = bdr

            for c, v in enumerate(stats_vals, 1):
                cell = ws.cell(row=3, column=c, value=v)
                cell.fill = PatternFill('solid', fgColor=color)
                cell.alignment = ctr; cell.border = bdr
                cell.font = Font(bold=True)

            # Data table header — RMS + Peak (1-second rolling window)
            data_hdrs = ['Time (s)',
                         'RMS X (g)', 'RMS Y (g)', 'RMS Z (g)',
                         'Peak X (g)', 'Peak Y (g)', 'Peak Z (g)',
                         'Speed (RPM)']
            for c, h in enumerate(data_hdrs, 1):
                cell = ws.cell(row=5, column=c, value=h)
                cell.font = Font(bold=True, color='FFFFFF')
                cell.fill = PatternFill('solid', fgColor='1e1e2e')
                cell.alignment = ctr; cell.border = bdr

            # Data rows (downsampled to max 5000 rows)
            idx  = np.where(mask)[0]
            step = max(1, len(idx) // 5000)
            for row_n, i in enumerate(idx[::step], 6):
                row_data = [round(float(times[i]),   4),
                            round(float(rms_xs[i]),  6),
                            round(float(rms_ys[i]),  6),
                            round(float(rms_zs[i]),  6),
                            round(float(peak_xs[i]), 6),
                            round(float(peak_ys[i]), 6),
                            round(float(peak_zs[i]), 6),
                            round(float(rpms[i]),    1)]
                for c, v in enumerate(row_data, 1):
                    cell = ws.cell(row=row_n, column=c, value=v)
                    cell.alignment = ctr; cell.border = bdr

            # Column widths
            for col, w in enumerate([14, 13, 13, 13, 13, 13, 13, 14], 1):
                ws.column_dimensions[
                    openpyxl.utils.get_column_letter(col)].width = w

        # ── Sheet 5: General Info ─────────────────────────────────────────────
        ws_info = wb.create_sheet('General_Info')

        # FW duration
        fw_mask = regs == 4
        fw_time = (float(times[fw_mask][-1] - times[fw_mask][0])
                   if np.any(fw_mask) else 0.0)

        info_data = [
            ('Motor P/N',     pn),
            ('Motor S/N',     sn),
            ('Test Date',     test_date),
            ('OverSpeed',     f'{overspeed:.0f} RPM'),
            ('wMecShort',     f'{wmec_short:.0f} RPM'),
            ('wMecOpen',      f'{wmec_open:.0f} RPM'),
            ('FW Duration',   f'{fw_time:.1f} s'),
            ('Sample Rate',   f'{SAMPLE_RATE/1000:.1f} kHz'),
            ('Test Duration', f'{times[-1]:.1f} s'),
            ('Accel CSV',     accel_csv.name),
        ]

        ws_info.merge_cells('A1:B1')
        ws_info['A1'] = f'NVH Test — Motor {pn}  S/N {sn}'
        ws_info['A1'].font = Font(bold=True, size=13, color='FFFFFF')
        ws_info['A1'].fill = PatternFill('solid', fgColor='1a1a2e')
        ws_info['A1'].alignment = ctr

        for row_n, (k, v) in enumerate(info_data, 2):
            ws_info.cell(row=row_n, column=1, value=k).font = Font(bold=True)
            ws_info.cell(row=row_n, column=2, value=v)

        ws_info.column_dimensions['A'].width = 18
        ws_info.column_dimensions['B'].width = 30

        # Save
        out = save_dir / f'NVH_Summary_{pn}_{sn}_{ts}.xlsx'
        wb.save(str(out))
        _log(f'XLSX saved: {out}')

    except Exception as e:
        _log(f'XLSX error: {e}\n{traceback.format_exc()}')

# ==============================================================================
# DAQ LOOP
# ==============================================================================
def _daq_loop(save_folder):
    global _is_running, _cur_rpm
    _log('DAQ started')

    try:
        cfg        = json.loads(_CFG.read_text())
        pn         = cfg.get('motor_pn',   'Motor')
        sn         = cfg.get('motor_sn',   '0000')
        overspeed  = float(cfg.get('overspeed',  12000))
        wmec_short = float(cfg.get('wmec_short', 3000))
        wmec_open  = float(cfg.get('wmec_open',  1000))
        test_date  = cfg.get('test_date',  datetime.now().strftime('%Y-%m-%d %H:%M:%S'))

        ts       = datetime.now().strftime('%Y%m%d_%H%M%S')
        folder   = f'{pn}_{sn}_{ts}'
        save_dir = Path(save_folder).resolve() / folder
        save_dir.mkdir(parents=True, exist_ok=True)

        accel_csv = save_dir / f'accel_{pn}_{sn}_{ts}.csv'
        rms_csv   = save_dir / f'rms_{pn}_{sn}_{ts}.csv'

        _log(f'PN={pn} SN={sn} OvrSpd={overspeed} '
             f'wMecShort={wmec_short} wMecOpen={wmec_open}')
        _log(f'Saving to: {save_dir}')

        buf_size = int(SAMPLE_RATE * 2.0)
        buf_t    = np.zeros(buf_size)
        buf_d    = np.zeros((3, buf_size))
        t_el     = 0.0
        prev_reg = 1
        max_rpm  = 0.0

        # Storage for post-processing
        all_t = []; all_x = []; all_y = []; all_z = []

        # Simple DC removal using exponential moving average (no scipy needed)
        # Time constant = 1/(2*pi*2Hz) ≈ 0.08s → alpha = 1 - exp(-1/(0.08*6400))
        _alpha = 1.0 - np.exp(-2.0 * np.pi * 2.0 / SAMPLE_RATE)  # ~0.002
        _dc    = [0.0, 0.0, 0.0]  # running DC estimate per channel

        with open(accel_csv, 'w', newline='') as f:
            writer = csv.writer(f)
            writer.writerow(['Time_s', 'X_Axis_g', 'Y_Axis_g', 'Z_Axis_g',
                             'Speed_RPM', 'Region'])

            with nidaqmx.Task() as task:
                for ax, ch in CHANNELS.items():
                    task.ai_channels.add_ai_accel_chan(
                        ch['physical'],
                        name_to_assign_to_channel=ax,
                        terminal_config=TerminalConfiguration.PSEUDO_DIFF,
                        min_val=-ACCEL_RANGE, max_val=ACCEL_RANGE,
                        units=nidaqmx.constants.AccelUnits.G,
                        sensitivity=ch['sensitivity'],
                        sensitivity_units=AccelSensitivityUnits.MILLIVOLTS_PER_G,
                        current_excit_source=ExcitationSource.INTERNAL,
                        current_excit_val=IEPE_CURRENT)

                task.timing.cfg_samp_clk_timing(
                    SAMPLE_RATE,
                    sample_mode=AcquisitionType.CONTINUOUS,
                    samps_per_chan=SAMPLE_RATE * 10)

                reader = AnalogMultiChannelReader(task.in_stream)
                task.start()
                _cur_rpm = 0.0
                _log('DAQ task running')

                t_el = 0.0
                prev_reg = 1
                max_rpm = 0.0
                overspeed_start_t = None  # Track when Region 2 starts

                n_chunk = 0
                while _is_running:
                    avail = task.in_stream.avail_samp_per_chan
                    if avail < MIN_READ:
                        time.sleep(0.005)
                        continue

                    # Read RPM from shared file
                    try:
                        _cur_rpm = float(_RPM.read_text().strip())
                    except Exception:
                        pass
                    snap = _cur_rpm
                    if snap > max_rpm:
                        max_rpm = snap

                    # Region detection using 80-second timer for OverSpeed phase
                    prev_reg, overspeed_start_t = _get_region(
                        snap, overspeed, wmec_open, prev_reg, t_el, overspeed_start_t
                    )
                    try:
                        _REGION.write_text(
                            f'{prev_reg}|{REGION_NAMES[prev_reg]}')
                    except Exception:
                        pass

                    # Read DAQ
                    buf = np.zeros((3, avail))
                    reader.read_many_sample(buf,
                        number_of_samples_per_channel=avail, timeout=5.0)

                    # HP filter via exponential moving average DC subtraction
                    # Initialize DC estimate from first sample to avoid transient
                    if n_chunk == 0:
                        for i in range(3):
                            _dc[i] = buf[i][0]
                    for i in range(3):
                        filtered = np.zeros(len(buf[i]))
                        dc = _dc[i]
                        for j in range(len(buf[i])):
                            dc = dc + _alpha * (buf[i][j] - dc)
                            filtered[j] = buf[i][j] - dc
                        _dc[i] = dc
                        buf[i] = filtered

                    n  = avail
                    ct = t_el + np.arange(n) / SAMPLE_RATE
                    t_el += n / SAMPLE_RATE

                    # Write accel CSV
                    for i in range(n):
                        writer.writerow([
                            f'{ct[i]:.6f}',
                            f'{buf[0,i]:.6f}', f'{buf[1,i]:.6f}',
                            f'{buf[2,i]:.6f}',
                            f'{snap:.1f}', prev_reg])

                    # Store for post-processing
                    all_t.extend(ct.tolist())
                    all_x.extend(buf[0].tolist())
                    all_y.extend(buf[1].tolist())
                    all_z.extend(buf[2].tolist())
                    f.flush()

                    # Update shared buffer for GUI
                    buf_t = np.roll(buf_t, -n)
                    buf_d = np.roll(buf_d, -n, axis=1)
                    buf_t[-n:] = ct
                    buf_d[:, -n:] = buf
                    np.save(str(_DATA), np.vstack([
                        buf_t, buf_d,
                        np.full(buf_size, snap),
                        np.full(buf_size, prev_reg),
                        np.full(buf_size, max_rpm)]))

                    n_chunk += 1
                    if n_chunk % 50 == 0:
                        _log(f't={t_el:.1f}s RPM={snap:.0f} '
                             f'R={REGION_NAMES[prev_reg]}')

        _log(f'Accel CSV saved: {accel_csv}')

        # ── Post-processing: RMS CSV ──────────────────────────────────────────
        _log('Computing RMS CSV...')
        try:
            ta = np.array(all_t)
            xa = np.array(all_x)
            ya = np.array(all_y)
            za = np.array(all_z)

            # Velocity via FFT integration
            vx = _accel_to_vel_mms(xa)
            vy = _accel_to_vel_mms(ya)
            vz = _accel_to_vel_mms(za)

            # Skip first/last 1s (HP filter settling)
            skip = SAMPLE_RATE
            if len(ta) > skip * 2:
                ta = ta[skip:-skip]; xa = xa[skip:-skip]
                ya = ya[skip:-skip]; za = za[skip:-skip]
                vx = vx[skip:-skip]; vy = vy[skip:-skip]; vz = vz[skip:-skip]

            # Rolling 1-second RMS
            rms_gx = _rolling_rms(xa, RMS_WIN)
            rms_gy = _rolling_rms(ya, RMS_WIN)
            rms_gz = _rolling_rms(za, RMS_WIN)
            rms_vx = _rolling_rms(vx, RMS_WIN)
            rms_vy = _rolling_rms(vy, RMS_WIN)
            rms_vz = _rolling_rms(vz, RMS_WIN)

            # Downsample to max 100k rows
            step = max(1, len(ta) // 100000)

            with open(rms_csv, 'w', newline='') as fv:
                wv = csv.writer(fv)
                wv.writerow(['Time_s',
                             'X_g_RMS', 'Y_g_RMS', 'Z_g_RMS',
                             'VX_mms_RMS', 'VY_mms_RMS', 'VZ_mms_RMS'])
                for i in range(0, len(ta), step):
                    wv.writerow([f'{ta[i]:.6f}',
                                 f'{rms_gx[i]:.6f}',
                                 f'{rms_gy[i]:.6f}',
                                 f'{rms_gz[i]:.6f}',
                                 f'{rms_vx[i]:.4f}',
                                 f'{rms_vy[i]:.4f}',
                                 f'{rms_vz[i]:.4f}'])
            _log(f'RMS CSV saved: {rms_csv}')

        except Exception as e:
            _log(f'RMS CSV error: {e}\n{traceback.format_exc()}')

        # ── XLSX ──────────────────────────────────────────────────────────────
        _make_xlsx(accel_csv, pn, sn, overspeed, wmec_short,
                   wmec_open, test_date, save_dir, ts)

    except Exception as e:
        _log(f'DAQ ERROR: {e}\n{traceback.format_exc()}')


# ==============================================================================
# PUBLIC FUNCTIONS — called by TestStand
# ==============================================================================
def start_recording(save_folder=r'C:\Users\mohammed.albunde\recordings'):
    global _is_running, _daq_thread, _gui_process, _cur_rpm

    _COMM.mkdir(parents=True, exist_ok=True)
    _LOG.write_text('')
    _log('start_recording called')

    _CMD.write_text('RUN')
    _RPM.write_text('0')
    _REGION.write_text('1|Ramp_Up')
    _cur_rpm    = 0.0
    _is_running = True

    _daq_thread = threading.Thread(
        target=_daq_loop, args=(save_folder,), daemon=True)
    _daq_thread.start()

    time.sleep(1.0)

    py  = sys.executable
    gui = str(Path(__file__).parent / 'NVH_GUI.py')
    _log(f'Launching GUI: {gui}')
    _gui_process = subprocess.Popen(
        [py, gui], creationflags=subprocess.CREATE_NEW_CONSOLE)

    _log('start_recording returned to TestStand')


def stop_recording(wait_seconds=5.0):
    global _is_running, _gui_process

    _log(f'stop_recording — waiting {wait_seconds}s')
    time.sleep(float(wait_seconds))
    _is_running = False
    time.sleep(2.0)

    try:
        _CMD.write_text('STOP')
    except Exception:
        pass

    if _gui_process and _gui_process.poll() is None:
        time.sleep(3.0)
        _gui_process.terminate()

    _log('stop_recording done')
