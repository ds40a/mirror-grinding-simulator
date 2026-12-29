from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QFormLayout,
    QDoubleSpinBox, QPushButton, QLabel, QGroupBox,
    QTextEdit, QCheckBox, QComboBox
)
from plots import SurfacePlotCanvas
from simulator import ABRASIVE_PRESETS

class Ui_MainWindow:
    def setup_ui(self, main_window):
        main_window.setWindowTitle("Моделювання шліфування та параболізації дзеркала (PySide6)")
        main_window.resize(1200, 920)

        main_widget = QWidget()
        main_window.setCentralWidget(main_widget)
        layout = QHBoxLayout(main_widget)

        control_panel = QVBoxLayout()

        # --- 1. Геометрія та цільова поверхня ---
        geom_group = QGroupBox("Геометрія та цільова форма")
        geom_form = QFormLayout()

        self.spin_dm = QDoubleSpinBox()
        self.spin_dm.setRange(50.0, 2000.0)
        self.spin_dm.setValue(200.0)
        self.spin_dm.setSuffix(" мм")

        self.spin_focal = QDoubleSpinBox()
        self.spin_focal.setRange(100.0, 50000.0)
        self.spin_focal.setValue(1000.0)
        self.spin_focal.setSingleStep(50.0)
        self.spin_focal.setSuffix(" мм")

        self.spin_dt = QDoubleSpinBox()
        self.spin_dt.setRange(10.0, 2000.0)
        self.spin_dt.setValue(130.0)
        self.spin_dt.setSuffix(" мм")

        self.chk_auto_roc = QCheckBox("Найближчий радіус (Авто)")
        self.chk_auto_roc.setChecked(True)

        self.spin_roc = QDoubleSpinBox()
        self.spin_roc.setRange(-100000.0, 100000.0)
        self.spin_roc.setValue(2000.0)
        self.spin_roc.setSingleStep(100.0)
        self.spin_roc.setSuffix(" мм")
        self.spin_roc.setEnabled(False)

        self.spin_conic = QDoubleSpinBox()
        self.spin_conic.setRange(-10.0, 10.0)
        self.spin_conic.setDecimals(3)
        self.spin_conic.setSingleStep(0.1)
        self.spin_conic.setValue(0.0)
        self.spin_conic.setToolTip("0.0 = сфера, -1.0 = параболоїд, < -1.0 = гіперболоїд")

        btn_preset_layout = QHBoxLayout()
        self.btn_sphere = QPushButton("Сфера (K=0)")
        self.btn_parabola = QPushButton("Парабола (K=-1)")
        btn_preset_layout.addWidget(self.btn_sphere)
        btn_preset_layout.addWidget(self.btn_parabola)

        geom_form.addRow("Діаметр дзеркала:", self.spin_dm)
        geom_form.addRow("Фокусна відстань (F):", self.spin_focal)
        geom_form.addRow("Діаметр шліфувальника:", self.spin_dt)
        geom_form.addRow("Режим радіуса:", self.chk_auto_roc)
        geom_form.addRow("Радіус кривизни (ROC):", self.spin_roc)
        geom_form.addRow("Конічна стала (K):", self.spin_conic)
        geom_form.addRow("", btn_preset_layout)
        geom_group.setLayout(geom_form)

        # --- 2. Кінематика та штрих ---
        kin_group = QGroupBox("Кінематика та штрих")
        kin_form = QFormLayout()

        self.spin_offset = QDoubleSpinBox()
        self.spin_offset.setRange(0.0, 1000.0)
        self.spin_offset.setValue(20.0)
        self.spin_offset.setSuffix(" мм")

        self.spin_stroke = QDoubleSpinBox()
        self.spin_stroke.setRange(0.0, 1000.0)
        self.spin_stroke.setValue(40.0)
        self.spin_stroke.setSuffix(" мм")

        self.spin_spm = QDoubleSpinBox()
        self.spin_spm.setRange(0.0, 120.0)
        self.spin_spm.setValue(25.0)
        self.spin_spm.setSuffix(" хід/хв")

        self.spin_rpm_m = QDoubleSpinBox()
        self.spin_rpm_m.setRange(-200.0, 200.0)
        self.spin_rpm_m.setValue(10.0)
        self.spin_rpm_m.setSuffix(" об/хв")

        self.spin_rpm_t = QDoubleSpinBox()
        self.spin_rpm_t.setRange(-200.0, 200.0)
        self.spin_rpm_t.setValue(13.0)
        self.spin_rpm_t.setSuffix(" об/хв")

        kin_form.addRow("Базове зміщення (offset):", self.spin_offset)
        kin_form.addRow("Довжина штриха (розмах):", self.spin_stroke)
        kin_form.addRow("Частота штрихів:", self.spin_spm)
        kin_form.addRow("Оберти дзеркала:", self.spin_rpm_m)
        kin_form.addRow("Оберти шліфувальника:", self.spin_rpm_t)
        kin_group.setLayout(kin_form)

        # --- 3. Параметри процесу та вибір абразиву ---
        proc_group = QGroupBox("Режим обробки та абразив")
        proc_form = QFormLayout()

        self.combo_abrasive = QComboBox()
        for name, k_val in ABRASIVE_PRESETS.items():
            self.combo_abrasive.addItem(name, userData=k_val)
        self.combo_abrasive.setCurrentIndex(1)

        self.spin_time = QDoubleSpinBox()
        self.spin_time.setRange(1.0, 86400.0)
        self.spin_time.setSingleStep(60.0)
        self.spin_time.setValue(600.0)
        self.spin_time.setSuffix(" с")

        self.spin_load = QDoubleSpinBox()
        self.spin_load.setRange(0.1, 100.0)
        self.spin_load.setValue(2.0)
        self.spin_load.setSuffix(" кг")

        proc_form.addRow("Абразив (k Престона):", self.combo_abrasive)
        proc_form.addRow("Час сеансу:", self.spin_time)
        proc_form.addRow("Навантаження:", self.spin_load)
        proc_group.setLayout(proc_form)

        # --- Ручне керування ---
        self.btn_run = QPushButton("Запустити ручний цикл")
        self.btn_run.setStyleSheet(
            "background-color: #2e7d32; color: white; font-weight: bold; padding: 7px;"
        )

        self.btn_reset = QPushButton("Скинути поверхню (нова заготовка)")

        # --- Блок авто-оптимізації ---
        opt_group = QGroupBox("Авто-підбір послідовності до цільової форми")
        opt_layout = QVBoxLayout()

        self.btn_full_plan = QPushButton("Розрахувати план з нуля (за D і F)")
        self.btn_full_plan.setStyleSheet(
            "background-color: #6a1b9a; color: white; font-weight: bold; padding: 7px;"
        )

        self.btn_optimize = QPushButton("1. Розрахувати рецепт виправлення")
        self.btn_optimize.setStyleSheet(
            "background-color: #1565c0; color: white; font-weight: bold; padding: 7px;"
        )

        self.btn_apply_recipe = QPushButton("2. Виконати весь рецепт автоматично")
        self.btn_apply_recipe.setEnabled(False)

        self.txt_recipe = QTextEdit()
        self.txt_recipe.setReadOnly(True)
        self.txt_recipe.setMaximumHeight(115)
        self.txt_recipe.setPlaceholderText(
            "Оберіть абразив, цільову форму та натисніть «Розрахувати рецепт»."
        )

        opt_layout.addWidget(self.btn_full_plan)
        opt_layout.addWidget(self.btn_optimize)
        opt_layout.addWidget(self.txt_recipe)
        opt_layout.addWidget(self.btn_apply_recipe)
        opt_group.setLayout(opt_layout)

        self.lbl_stats = QLabel()
        self.lbl_stats.setStyleSheet(
            "background-color: #f0f0f0; padding: 8px; border-radius: 5px; color: black;"
        )

        self.btn_save_report = QPushButton("Зберегти звіт та графіки")
        self.btn_save_report.setStyleSheet("padding: 7px; font-weight: bold;")

        control_panel.addWidget(geom_group)
        control_panel.addWidget(kin_group)
        control_panel.addWidget(proc_group)
        control_panel.addWidget(self.btn_run)
        control_panel.addWidget(self.btn_reset)
        control_panel.addWidget(opt_group)
        control_panel.addWidget(self.lbl_stats)
        control_panel.addWidget(self.btn_save_report)
        control_panel.addStretch()

        # --- Графіки ---
        self.plot_canvas = SurfacePlotCanvas(main_window)

        layout.addLayout(control_panel, 1)
        layout.addWidget(self.plot_canvas, 3)
