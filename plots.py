import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure


class SurfacePlotCanvas(FigureCanvas):
    def __init__(self, parent=None):
        self.fig = Figure(figsize=(8, 8))
        super().__init__(self.fig)
        self.setParent(parent)

        self.cbar = None
        gs = self.fig.add_gridspec(2, 1, height_ratios=[1.45, 1], hspace=0.35)
        self.ax_2d = self.fig.add_subplot(gs[0])
        self.ax_1d = self.fig.add_subplot(gs[1])
        self.ax_cbar = self.fig.add_axes([0.85, 0.48, 0.025, 0.44])

        self.mpl_connect("draw_event", self._align_axes)

    def _align_axes(self, event=None):
        pos_2d = self.ax_2d.get_position()
        pos_1d = self.ax_1d.get_position()

        new_pos_1d = [pos_2d.x0, pos_1d.y0, pos_2d.width, pos_1d.height]
        if [round(v, 5) for v in pos_1d.bounds] != [round(v, 5) for v in new_pos_1d]:
            self.ax_1d.set_position(new_pos_1d)

        new_pos_cbar = [pos_2d.x1 + 0.02, pos_2d.y0, 0.025, pos_2d.height]
        pos_cbar = self.ax_cbar.get_position()
        if [round(v, 5) for v in pos_cbar.bounds] != [round(v, 5) for v in new_pos_cbar]:
            self.ax_cbar.set_position(new_pos_cbar)

    def render(self, dev_nm, mirror_radius, grid_size):
        rm = mirror_radius

        # 1. 2D-карта відхилень
        self.ax_2d.clear()
        im = self.ax_2d.imshow(
            dev_nm,
            extent=[-rm, rm, -rm, rm],
            origin='lower',
            cmap='jet',
            aspect='equal'
        )
        self.ax_2d.set_anchor('C')
        self.ax_2d.axvline(0, color='white', linestyle=':', linewidth=0.9, alpha=0.7)
        self.ax_2d.axhline(0, color='white', linestyle=':', linewidth=0.9, alpha=0.7)
        self.ax_2d.set_title("Карта відхилень від еталонної сфери (нм)")
        self.ax_2d.set_xlabel("X (мм)")
        self.ax_2d.set_ylabel("Y (мм)")
        self.ax_2d.set_xlim(-rm, rm)
        self.ax_2d.set_ylim(-rm, rm)

        self.ax_cbar.clear()
        self.cbar = self.fig.colorbar(im, cax=self.ax_cbar)
        self.cbar.set_label("Відхилення (нм)")

        # 2. Поперечний переріз по центру
        self.ax_1d.clear()
        mid = grid_size // 2
        r_axis = np.linspace(-rm, rm, grid_size)
        profile = dev_nm[mid, :]

        self.ax_1d.plot(r_axis, profile, linewidth=2, color='#1565c0')
        self.ax_1d.axhline(0, color='gray', linestyle='--', linewidth=1)
        self.ax_1d.axvline(0, color='gray', linestyle=':', linewidth=1)
        self.ax_1d.set_xlim(-rm, rm)
        self.ax_1d.set_title("Профіль відхилення від еталонної сфери")
        self.ax_1d.set_xlabel("Радіус дзеркала (мм)")
        self.ax_1d.set_ylabel("Відхилення (нм)")
        self.ax_1d.grid(True, alpha=0.3)

        self.fig.subplots_adjust(left=0.10, right=0.86, top=0.94, bottom=0.08)
        self.draw()
