import tkinter as tk
import numpy as np
import matplotlib.pyplot as plt
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg

def plot_linearity_data(teta, tetatics, sample_rate, parent=None, title="Linearity Test: teta and tetatics over time"):
    """
    Plots teta and tetatics against time in a Tkinter window with a dark/black theme.
    
    Parameters:
    - teta (array-like): Actual or target theta values.
    - tetatics (array-like): Encoder/tick theta values.
    - sample_rate (float or int): Sampling frequency in Hz (samples per second).
    - parent (tk.Tk or tk.Toplevel, optional): Parent Tkinter widget. If None, creates a new Toplevel window.
    - title (str): Window and plot title.
    """
    # 1. Convert inputs to numpy arrays for safety
    teta = np.asarray(teta)
    tetatics = np.asarray(tetatics)
    
    # Ensure equal length for plotting
    num_samples = min(len(teta), len(tetatics))
    teta = teta[:num_samples]
    tetatics = tetatics[:num_samples]
    
    # 2. Calculate time vector (in seconds) based on sample rate
    time_vector = np.arange(num_samples) / float(sample_rate)
    
    # 3. Setup Tkinter window
    if parent is None:
        win = tk.Toplevel()
        win.title(title)
        win.geometry("800x500")
        win.configure(bg="black")
    else:
        win = tk.Frame(parent, bg="black")
        win.pack(fill=tk.BOTH, expand=True)

    # 4. Create Matplotlib Figure & Axes with black background
    fig, ax = plt.subplots(figsize=(8, 5), dpi=100)
    fig.patch.set_facecolor('#000000')
    ax.set_facecolor('#000000')
    
    # Plot curves (Light Red and Light Green continuous lines)
    ax.plot(time_vector, teta, label='teta', color='#FF6B6B', linewidth=1.8)
    ax.plot(time_vector, tetatics, label='tetatics', color='#51CF66', linestyle='-', linewidth=1.5)
    
    # Graph Formatting for Dark Theme
    ax.set_title(title, fontsize=12, fontweight='bold', pad=10, color='#FFFFFF')
    ax.set_xlabel("Time (s)", fontsize=10, color='#FFFF12')
    ax.set_ylabel("Angle / Position", fontsize=10, color='#FFFF12')
    
    # White axis ticks and labels
    ax.tick_params(colors='#FFFFFF', which='both')
    
    # White axis spines (borders)
    for spine in ax.spines.values():
        spine.set_color('#FFFFFF')
        
    # Subtle dark grid
    ax.grid(True, linestyle=':', alpha=0.4, color='#888888')
    
    # Dark styled legend
    legend = ax.legend(loc='upper right', frameon=True, facecolor='#1A1A1A', edgecolor='#444444')
    for text in legend.get_texts():
        text.set_color('#FFFFFF')

    fig.tight_layout()

    # 5. Embed Figure in Tkinter Canvas
    canvas = FigureCanvasTkAgg(fig, master=win)
    canvas.draw()
    canvas_widget = canvas.get_tk_widget()
    canvas_widget.configure(bg="black", highlightthickness=0)
    canvas_widget.pack(fill=tk.BOTH, expand=True)
    
    return win, fig, ax

if __name__ == "__main__":
    root = tk.Tk()
    root.withdraw() # Hide root window if running standalone plot

    # Sample Data (100 Hz sampling rate, 5 seconds duration)
    fs = 100
    t = np.linspace(0, 5, fs * 5)
    
    # Example curves
    teta_data = np.sin(2 * np.pi * 0.5 * t)
    tetatics_data = teta_data + np.random.normal(0, 20, len(t))

    # Call the helper function
    plot_linearity_data(teta=teta_data, tetatics=tetatics_data, sample_rate=fs)

    root.mainloop()