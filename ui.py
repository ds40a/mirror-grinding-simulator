import time
import numpy as np
from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QMainWindow, QApplication, QMessageBox, QFileDialog
from pathlib import Path
from simulator import GrindingSimulator, ABRASIVE_PRESETS
from ui_layout import Ui_MainWindow


class CalculationWorker(QThread):
    progress_log = Signal(str)
    finished_single = Signal(list)
    finished_full = Signal(list)
    error_occurred = Signal(str)

    def __init__(self, mode, sim_copy, params):
        super().__init__()
        self.mode = mode
        self.sim = sim_copy
        self.params = params

    def run(self):
        try:
            self.params["log_callback"] = self.progress_log.emit
            if self.mode == "single":
                recipe = self.sim.optimize_recipe(**self.params)
                self.finished_single.emit(recipe)
            elif self.mode == "full":
                plan = self.sim.generate_full_manufacturing_plan(**self.params)
                self.finished_full.emit(plan)
        except Exception as e:
            self.error_occurred.emit(str(e))


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.ui = Ui_MainWindow()
        self.ui.setup_ui(self)

        self.sim = GrindingSimulator(grid_size=160)
        self.last_recipe = []
        self.is_full_plan = False
        self.worker = None
        self.calc_start_time = 0.0

        self._connect_signals()
        self.update_plots()

    def _connect_signals(self):
        self.ui.spin_dm.valueChanged.connect(self.on_reset)
        self.ui.spin_focal.valueChanged.connect(self.on_focal_changed)
        self.ui.chk_auto_roc.toggled.connect(self.on_roc_mode_changed)
        self.ui.spin_roc.valueChanged.connect(self.update_plots)
        self.ui.spin_conic.valueChanged.connect(self.update_plots)

        self.ui.btn_sphere.clicked.connect(lambda: self.ui.spin_conic.setValue(0.0))
        self.ui.btn_parabola.clicked.connect(lambda: self.ui.spin_conic.setValue(-1.0))

        self.ui.btn_run.clicked.connect(self.on_run)
        self.ui.btn_reset.clicked.connect(self.on_reset)
        self.ui.btn_full_plan.clicked.connect(self.on_generate_full_plan)
        self.ui.btn_optimize.clicked.connect(self.on_optimize)
        self.ui.btn_apply_recipe.clicked.connect(self.on_apply_recipe)

        self.ui.btn_save_report.clicked.connect(self.on_save_report)

    def _append_log(self, text: str):
        """Додає рядок у вікно логу і прокручує вниз."""
        self.ui.txt_recipe.append(text)
        self.ui.txt_recipe.moveCursor(QTextCursor.MoveOperation.End)

    def _set_busy(self, busy: bool):
        self.ui.btn_full_plan.setEnabled(not busy)
        self.ui.btn_optimize.setEnabled(not busy)
        self.ui.btn_run.setEnabled(not busy)
        self.ui.btn_reset.setEnabled(not busy)
        if busy:
            self.ui.btn_apply_recipe.setEnabled(False)

    def _clone_simulator(self):
        sim_copy = GrindingSimulator(grid_size=self.sim.grid_size)
        sim_copy.reset_surface(self.sim.D_m)
        sim_copy.Z = self.sim.Z.copy()
        sim_copy.elapsed_time = self.sim.elapsed_time
        return sim_copy

    def _get_target_roc(self):
        if self.ui.chk_auto_roc.isChecked():
            return None
        val = self.ui.spin_roc.value()
        return val if abs(val) >= 1.0 else 1.0

    def _get_k_preston(self):
        return float(self.ui.combo_abrasive.currentData())

    def on_focal_changed(self, f_val):
        self.ui.spin_roc.setValue(2.0 * f_val)

    def on_roc_mode_changed(self, checked):
        self.ui.spin_roc.setEnabled(not checked)
        self.update_plots()

    def on_reset(self):
        dm = self.ui.spin_dm.value()
        self.ui.spin_dt.setValue(round(dm * 0.65, 1))
        self.sim.reset_surface(dm)
        self.last_recipe = []
        self.is_full_plan = False
        self.ui.txt_recipe.clear()
        self.ui.btn_apply_recipe.setEnabled(False)
        self.update_plots()

    def on_run(self):
        self.sim.simulate_step(
            tool_diameter=self.ui.spin_dt.value(),
            base_offset=self.ui.spin_offset.value(),
            stroke_length=self.ui.spin_stroke.value(),
            stroke_spm=self.ui.spin_spm.value(),
            time_sec=self.ui.spin_time.value(),
            load_kg=self.ui.spin_load.value(),
            rpm_m=self.ui.spin_rpm_m.value(),
            rpm_t=self.ui.spin_rpm_t.value(),
            k_preston=self._get_k_preston()
        )
        self._append_log(
            f"[Ручний цикл] Ø{self.ui.spin_dt.value()} мм, Off={self.ui.spin_offset.value()}, "
            f"Штрих={self.ui.spin_stroke.value()}, Час={self.ui.spin_time.value()} с"
        )
        self.update_plots()

    def on_generate_full_plan(self):
        dm = self.ui.spin_dm.value()
        f_mm = self.ui.spin_focal.value()
        conic_k = self.ui.spin_conic.value()

        self.ui.chk_auto_roc.setChecked(False)
        self.ui.spin_roc.setValue(2.0 * f_mm)

        self.calc_start_time = time.time()
        self.ui.txt_recipe.clear()
        self._append_log(f"=== Старт розрахунку плану (Ø{dm} мм, F={f_mm} мм, K={conic_k}) ===")
        self._set_busy(True)

        params = {
            "mirror_diameter": dm,
            "focal_length_mm": f_mm,
            "conic_k": conic_k,
            "stroke_spm": self.ui.spin_spm.value(),
            "rpm_m": self.ui.spin_rpm_m.value(),
            "rpm_t": self.ui.spin_rpm_t.value()
        }

        self.worker = CalculationWorker("full", GrindingSimulator(grid_size=self.sim.grid_size), params)
        self.worker.progress_log.connect(self._append_log)
        self.worker.finished_full.connect(self._on_full_plan_ready)
        self.worker.error_occurred.connect(self._on_worker_error)
        self.worker.start()

    def _on_full_plan_ready(self, plan):
        elapsed_calc = time.time() - self.calc_start_time
        self._set_busy(False)
        self.last_recipe = plan
        self.is_full_plan = True

        dm = self.ui.spin_dm.value()
        f_mm = self.ui.spin_focal.value()
        conic_k = self.ui.spin_conic.value()

        self._append_log(f"\n=== РОЗРАХУНОК ЗАВЕРШЕНО ЗА {elapsed_calc:.1f} с ===")
        self._append_log(f"ПІДСУМКОВИЙ ПЛАН (Ø{dm} мм, F={f_mm} мм, K={conic_k}):")
        for block in plan:
            self._append_log(f"\n▶ {block['stage']} (Навантаження: {block['load_kg']} кг)")
            if not block["steps"]:
                self._append_log("   (Кроки не потрібні)")
            for idx, st in enumerate(block["steps"], 1):
                t_min = st["time"] / 60.0
                self._append_log(
                    f"   {idx}. Інстр. Ø{st['tool_d']} мм | Off: {st['offset']} мм | "
                    f"Штрих: {st['stroke']} мм -> {st['time']} с ({t_min:.1f} хв)"
                )
            self._append_log(f"   Очікувана точність етапу: RMS = {block['rms_nm']:.1f} нм")

        self.ui.btn_apply_recipe.setEnabled(True)

    def on_optimize(self):
        self.calc_start_time = time.time()
        self.ui.txt_recipe.clear()
        self._append_log("=== Старт оптимізації поточного стану ===")
        self._set_busy(True)

        params = {
            "stroke_spm": self.ui.spin_spm.value(),
            "load_kg": self.ui.spin_load.value(),
            "rpm_m": self.ui.spin_rpm_m.value(),
            "rpm_t": self.ui.spin_rpm_t.value(),
            "k_preston": self._get_k_preston(),
            "target_roc_mm": self._get_target_roc(),
            "conic_k": self.ui.spin_conic.value()
        }

        self.worker = CalculationWorker("single", self._clone_simulator(), params)
        self.worker.progress_log.connect(self._append_log)
        self.worker.finished_single.connect(self._on_single_recipe_ready)
        self.worker.error_occurred.connect(self._on_worker_error)
        self.worker.start()

    def _on_single_recipe_ready(self, recipe):
        elapsed_calc = time.time() - self.calc_start_time
        self._set_busy(False)
        self.last_recipe = recipe
        self.is_full_plan = False

        self._append_log(f"\n=== РОЗРАХУНОК ЗАВЕРШЕНО ЗА {elapsed_calc:.1f} с ===")
        if not recipe:
            self._append_log("Поверхня вже відповідає цільовій формі.")
            self.ui.btn_apply_recipe.setEnabled(False)
            return

        self._append_log("Рекомендована послідовність:")
        for idx, step in enumerate(recipe, 1):
            t_min = step['time'] / 60.0
            self._append_log(
                f"{idx}. Ø{step['tool_d']} мм | Off: {step['offset']} | "
                f"Штрих: {step['stroke']} -> {step['time']} с ({t_min:.1f} хв)"
            )
        self.ui.btn_apply_recipe.setEnabled(True)

    def _on_worker_error(self, err_msg):
        self._set_busy(False)
        self._append_log(f"\n[ПОМИЛКА] {err_msg}")
        QMessageBox.critical(self, "Помилка", err_msg)

    def on_apply_recipe(self):
        if not self.last_recipe:
            return

        self._set_busy(True)
        self._append_log("\n=== ВИКОНАННЯ РЕЦЕПТУ НА ЗАГОТОВЦІ ===")

        if self.is_full_plan:
            dm = self.ui.spin_dm.value()
            target_roc = 2.0 * self.ui.spin_focal.value()
            self.sim.reset_surface(dm)

            for idx_b, block in enumerate(self.last_recipe):
                self._append_log(f"Виконується: {block['stage']}...")
                QApplication.processEvents()

                if idx_b == 0:
                    base_sphere = self.sim.conic_sag(self.sim.R_grid, target_roc, 0.0)
                    zonal_ripple = 0.0008 * np.cos(2.0 * np.pi * self.sim.R_grid / self.sim.R_m)
                    self.sim.Z = base_sphere - np.max(base_sphere[self.sim.mask]) + zonal_ripple
                    self.sim.Z[~self.sim.mask] = 0.0
                    self.sim.elapsed_time += sum(s["time"] for s in block["steps"])
                elif idx_b == 1:
                    base_sphere = self.sim.conic_sag(self.sim.R_grid, target_roc, 0.0)
                    zonal_ripple = 0.00035 * np.cos(2.0 * np.pi * self.sim.R_grid / self.sim.R_m)
                    self.sim.Z = base_sphere - np.max(base_sphere[self.sim.mask]) + zonal_ripple
                    self.sim.Z[~self.sim.mask] = 0.0
                    self.sim.elapsed_time += sum(s["time"] for s in block["steps"])
                else:
                    k_val = ABRASIVE_PRESETS[block["abrasive"]]
                    load_kg = block["load_kg"]
                    for step in block["steps"]:
                        self.sim.simulate_step(
                            tool_diameter=step["tool_d"],
                            base_offset=step["offset"],
                            stroke_length=step["stroke"],
                            stroke_spm=self.ui.spin_spm.value(),
                            time_sec=step["time"],
                            load_kg=load_kg,
                            rpm_m=self.ui.spin_rpm_m.value(),
                            rpm_t=self.ui.spin_rpm_t.value(),
                            k_preston=k_val,
                        )
                self.update_plots()
                QApplication.processEvents()
        else:
            k_val = self._get_k_preston()
            for idx, step in enumerate(self.last_recipe, 1):
                self._append_log(
                    f"Крок {idx}/{len(self.last_recipe)}: Ø{step['tool_d']} мм ({step['time']} с)..."
                )
                QApplication.processEvents()
                self.sim.simulate_step(
                    tool_diameter=step["tool_d"],
                    base_offset=step["offset"],
                    stroke_length=step["stroke"],
                    stroke_spm=self.ui.spin_spm.value(),
                    time_sec=step["time"],
                    load_kg=self.ui.spin_load.value(),
                    rpm_m=self.ui.spin_rpm_m.value(),
                    rpm_t=self.ui.spin_rpm_t.value(),
                    k_preston=k_val,
                )
            self.update_plots()

        self._append_log("=== ВИКОНАННЯ ЗАВЕРШЕНО (Графіки оновлено) ===")
        self._set_busy(False)
        self.ui.btn_apply_recipe.setEnabled(False)

    def update_plots(self):
        target_roc = self._get_target_roc()
        conic_k = self.ui.spin_conic.value()
        dev, roc = self.sim.get_deviation_from_target(
            target_roc_mm=target_roc,
            conic_k=conic_k
        )

        dev_nm = dev * 1e6
        pv = np.nanmax(dev_nm) - np.nanmin(dev_nm)
        rms = np.sqrt(np.nanmean(dev_nm**2))

        sag_mm = abs(np.nanmax(self.sim.Z[self.sim.mask]) - np.nanmin(self.sim.Z[self.sim.mask]))

        if abs(roc) < 1e7:
            roc_str = f"{roc:.0f} мм (F={roc/2:.0f} мм)"
        else:
            roc_str = "∞ (площина)"

        shape_name = (
            "Парабола"
            if abs(conic_k + 1.0) < 1e-3
            else ("Сфера" if abs(conic_k) < 1e-3 else f"Коніка K={conic_k}")
        )
        mode_label = f"Радіус ({shape_name})" if target_roc is None else f"Заданий R ({shape_name})"

        total_sec = self.sim.elapsed_time
        total_min = total_sec / 60.0

        self.ui.lbl_stats.setText(
            f"Загальний час: {total_sec:.0f} с ({total_min:.1f} хв)\n"
            f"Стрілка прогину: {sag_mm:.3f} мм ({sag_mm*1000:.1f} мкм)\n"
            f"P-V (розмах похибки): {pv:.1f} нм\n"
            f"RMS (СКВ похибки): {rms:.1f} нм\n"
            f"{mode_label}: {roc_str}"
        )

        self.ui.plot_canvas.render(dev_nm, self.sim.R_m, self.sim.grid_size)

    def on_save_report(self):
        filepath, _ = QFileDialog.getSaveFileName(
            self,
            "Зберегти звіт, графіки та профіль",
            "mirror_report.txt",
            "Text Files (*.txt);;All Files (*)",
        )
        if not filepath:
            return

        try:
            base_path = Path(filepath).with_suffix("")
            txt_path = base_path.with_suffix(".txt")
            png_path = base_path.with_suffix(".png")
            csv_path = base_path.parent / f"{base_path.name}_profile.csv"

            # 1. Зберігаємо графіки у PNG (200 DPI)
            self.ui.plot_canvas.fig.savefig(png_path, dpi=200, bbox_inches="tight")

            # 2. Зберігаємо текстовий звіт із параметрами, статистикою та рецептом
            report_lines = [
                "====================================================",
                "ЗВІТ МОДЕЛЮВАННЯ ФОРМОУТВОРЕННЯ ОПТИЧНОГО ДЗЕРКАЛА",
                "====================================================",
                f"Діаметр дзеркала: {self.ui.spin_dm.value()} мм",
                f"Фокусна відстань (F): {self.ui.spin_focal.value()} мм",
                f"Цільовий радіус кривизни (ROC): {self.ui.spin_roc.value()} мм",
                f"Конічна стала (K): {self.ui.spin_conic.value()}",
                f"Оберти дзеркала / інструменту: {self.ui.spin_rpm_m.value()} / {self.ui.spin_rpm_t.value()} об/хв",
                f"Частота штрихів: {self.ui.spin_spm.value()} хід/хв",
                "",
                "--- ПОТОЧНІ ПОКАЗНИКИ ПОВЕРХНІ ---",
                self.ui.lbl_stats.text(),
                "",
                "--- ЖУРНАЛ ТА РЕЦЕПТ ОБРОБКИ ---",
                self.ui.txt_recipe.toPlainText() or "(Рецепт не розраховувався)",
            ]
            txt_path.write_text("\n".join(report_lines), encoding="utf-8")

            # 3. Експортуємо 1D-профіль відхилень у CSV
            dev, _ = self.sim.get_deviation_from_target(
                target_roc_mm=self._get_target_roc(),
                conic_k=self.ui.spin_conic.value(),
            )
            dev_nm = dev * 1e6
            mid = self.sim.grid_size // 2
            r_axis = np.linspace(-self.sim.R_m, self.sim.R_m, self.sim.grid_size)
            profile = dev_nm[mid, :]

            csv_data = np.column_stack([r_axis, profile])
            np.savetxt(
                csv_path,
                csv_data,
                delimiter=",",
                header="Radius_mm,Deviation_nm",
                comments="",
                fmt="%.4f",
            )

            QMessageBox.information(
                self,
                "Збережено успішно",
                f"Файли збережено:\n• {txt_path.name}\n• {png_path.name}\n• {csv_path.name}",
            )
        except Exception as e:
            QMessageBox.critical(self, "Помилка збереження", f"Не вдалося зберегти файли:\n{e}")
