import tkinter as tk
import numpy as np
import matplotlib
matplotlib.use("TkAgg")  # force an interactive Tk backend explicitly
from matplotlib.figure import Figure  # NOT pyplot -> avoids a second,
                                       # pyplot-managed window fighting with ours
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg

teta_history = []
tetatics_history = []


def add_linearity_sample(teta_val, tetatics_val):
    teta_history.append(teta_val)
    tetatics_history.append(tetatics_val)


def clear_linearity_data():
    teta_history.clear()
    tetatics_history.clear()


def plot_linearity_data(sample_rate=100, title="Linearity Test: teta and tetatics over time"):
    """
    Plots teta and tetatics against time in a dark-themed standalone Tkinter window.
    Owns its own Tk root every call instead of relying on tk._default_root,
    so state can't leak / get stuck between repeated calls from TestStand.
    """
    teta = np.asarray(teta_history)
    tetatics = np.asarray(tetatics_history)
    clear_linearity_data()

    num_samples = min(len(teta), len(tetatics))
    if num_samples == 0:
        print("Warning: No data to plot.")
        return None, None, None

    teta = teta[:num_samples]
    tetatics = tetatics[:num_samples]
    time_vector = np.arange(num_samples) / float(sample_rate)

    # Always build a fresh, dedicated root for this call. Don't check
    # tk._default_root -- if a previous call's hidden root was never
    # destroyed, that check silently skips mainloop() on every call
    # after the first, which is what causes the "flash and close".
    root = tk.Tk()
    root.withdraw()

    win = tk.Toplevel(root)
    win.title(title)
    win.geometry("800x500")
    win.configure(bg="black")

    fig = Figure(figsize=(8, 5), dpi=100)
    ax = fig.add_subplot(111)
    fig.patch.set_facecolor('#000000')
    ax.set_facecolor('#000000')

    ax.plot(time_vector, teta, label='teta', color='#FF6B6B', linewidth=1.8)
    ax.plot(time_vector, tetatics, label='tetatics', color='#51CF66', linestyle='-', linewidth=1.5)

    ax.set_title(title, fontsize=12, fontweight='bold', pad=10, color='#FFFFFF')
    ax.set_xlabel("Time (s)", fontsize=10, color='#FFFF12')
    ax.set_ylabel("Angle / Position", fontsize=10, color='#FFFF12')

    ax.tick_params(colors='#FFFFFF', which='both')
    for spine in ax.spines.values():
        spine.set_color('#FFFFFF')

    ax.grid(True, linestyle=':', alpha=0.4, color='#888888')

    legend = ax.legend(loc='upper right', frameon=True, facecolor='#1A1A1A', edgecolor='#444444')
    for text in legend.get_texts():
        text.set_color('#FFFFFF')

    fig.tight_layout()

    canvas = FigureCanvasTkAgg(fig, master=win)
    canvas.draw()
    canvas_widget = canvas.get_tk_widget()
    canvas_widget.configure(bg="black", highlightthickness=0)
    canvas_widget.pack(fill=tk.BOTH, expand=True)

    # Closing the plot window (or the hidden root) must fully tear the
    # WHOLE thing down -- root included -- and stop mainloop, so the
    # next call starts from a clean slate instead of an orphaned root.
    def _on_close():
        root.quit()      # stop mainloop
        root.destroy()   # actually free the Tk interpreter/window

    win.protocol("WM_DELETE_WINDOW", _on_close)
    root.protocol("WM_DELETE_WINDOW", _on_close)

    root.mainloop()

    return win, fig, ax