"""
Simulates how TestStand drives linearity_plot_fixed.py:
  - same interpreter/module stays "alive" across calls (module-level history lists)
  - a while loop calls add_linearity_sample() each iteration
  - after the loop exits, plot_linearity_data() is called as a separate "step"

Run this twice in a row (or just let it loop below) to confirm the second
plot window shows up correctly and mainloop() actually runs each time,
instead of flashing and closing like the original code did.
"""

import time
import numpy as np

from linearity import (
    add_linearity_sample,
    clear_linearity_data,
    plot_linearity_data,
    teta_history,
    tetatics_history,
)


def run_one_test_pass(pass_number, num_samples=200, sample_rate=100):
    print(f"\n=== TestStand pass {pass_number}: starting data acquisition loop ===")

    clear_linearity_data()  # just in case anything lingered from a previous "step"

    i = 0
    while i < num_samples:
        t = i / float(sample_rate)

        # Fake "measured" signal + a slightly noisy/nonlinear "tics" signal,
        # close enough to a linearity-test shape to be useful visually.
        teta_val = 10.0 * np.sin(2 * np.pi * 1.0 * t)
        tetatics_val = teta_val * 0.98 + np.random.normal(0, 0.15)

        add_linearity_sample(teta_val, tetatics_val)

        # Print statements at the end of each loop iteration, like you asked,
        # so you can watch the history arrays grow in the TestStand log/console.
        print(
            f"[pass {pass_number}] iter {i:03d} | "
            f"teta={teta_val:8.4f} | tetatics={tetatics_val:8.4f} | "
            f"teta_history_len={len(teta_history)} | "
            f"tetatics_history_len={len(tetatics_history)}"
        )

        i += 1
        time.sleep(0.005)  # tiny delay just to mimic real acquisition timing

    print(f"=== TestStand pass {pass_number}: loop finished, calling plot step ===")
    win, fig, ax = plot_linearity_data(
        sample_rate=sample_rate,
        title=f"Linearity Test Pass {pass_number}",
    )

    if win is None:
        print(f"[pass {pass_number}] plot_linearity_data returned no window (no data?)")
    else:
        print(f"[pass {pass_number}] plot window shown, close it to continue...")
    # plot_linearity_data() blocks on root.mainloop() until you close the window,
    # so execution only reaches here after you close it -- just like a TestStand
    # step waiting for the call to return before moving to the next step.


if __name__ == "__main__":
    # Two passes back-to-back is the important part of this test: it's what
    # would expose the stale tk._default_root bug in the original code,
    # since that bug only shows up from the SECOND call onward.
    run_one_test_pass(pass_number=1)
    run_one_test_pass(pass_number=2)

    print("\nBoth passes completed successfully -- if both plot windows displayed")
    print("and stayed open until you closed them, the fix is working.")