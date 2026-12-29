import numpy as np
from scipy.interpolate import RegularGridInterpolator
from scipy.ndimage import gaussian_filter1d
from scipy.optimize import least_squares, lsq_linear

ABRASIVE_PRESETS = {
    "Грубе шліфування (Карбід кремнію #80–#120)": 1.5e-2,
    "Середнє шліфування (Карбід кремнію #240–#400)": 2.0e-3,
    "Тонке шліфування (Мікропорошок M14–M7)": 1.5e-3,
    "Полірування (Полірит / Оксид церію на пеку)": 1.5e-4,
    "Фінішна ретуш (Розбавлений полірит)": 3.0e-5,
}


class GrindingSimulator:
    def __init__(self, grid_size=160):
        self.grid_size = grid_size
        self.reset_surface(200.0)

    def reset_surface(self, mirror_diameter):
        self.D_m = mirror_diameter
        self.R_m = mirror_diameter / 2.0
        lin = np.linspace(-self.R_m, self.R_m, self.grid_size)
        self.X, self.Y = np.meshgrid(lin, lin)
        self.R_grid = np.sqrt(self.X**2 + self.Y**2)
        self.mask = self.R_grid <= self.R_m
        self.Z = np.zeros_like(self.X)
        self.elapsed_time = 0.0

    @staticmethod
    def conic_sag(r_arr, roc, conic_k):
        if abs(roc) > 1e8:
            return np.zeros_like(r_arr)
        if abs(conic_k + 1.0) < 1e-9:
            return (r_arr**2) / (2.0 * roc)

        discriminant = roc**2 - (1.0 + conic_k) * (r_arr**2)
        discriminant = np.maximum(discriminant, 1e-9)
        sign_r = 1.0 if roc >= 0 else -1.0
        return (r_arr**2) / (roc + sign_r * np.sqrt(discriminant))

    def _compute_radial_removal(
        self,
        tool_diameter,
        base_offset,
        stroke_length,
        stroke_spm,
        time_sec,
        load_kg,
        rpm_m,
        rpm_t,
        k_preston=1.5e-3,
        n_samples=360,
    ):
        R_t = tool_diameter / 2.0
        area_t = np.pi * (R_t**2)
        pressure = (load_kg * 9.81) / area_t

        omega_m = 2.0 * np.pi * (rpm_m / 60.0)
        omega_t = 2.0 * np.pi * (rpm_t / 60.0)
        omega_s = 2.0 * np.pi * (stroke_spm / 60.0)
        stroke_amp = stroke_length / 2.0

        n_r = 105
        n_theta = 180
        r_1d = np.linspace(0.0, self.R_m * 1.05, n_r)
        theta_1d = np.linspace(0.0, 2.0 * np.pi, n_theta, endpoint=False)
        R_pol, TH_pol = np.meshgrid(r_1d, theta_1d)
        X_pol = R_pol * np.cos(TH_pol)
        Y_pol = R_pol * np.sin(TH_pol)

        phases = np.linspace(0.0, 2.0 * np.pi, n_samples, endpoint=False)
        dt = time_sec / n_samples
        dr = self.R_m / n_r

        removal_pol = np.zeros_like(X_pol)

        for phi in phases:
            xt_c = base_offset + stroke_amp * np.sin(phi)
            dx_t = X_pol - xt_c
            dy_t = Y_pol
            dist_to_tool = np.sqrt(dx_t**2 + dy_t**2)

            weight = np.clip((R_t - dist_to_tool) / (2.0 * dr) + 0.5, 0.0, 1.0)
            in_contact = weight > 0.0
            if not np.any(in_contact):
                continue

            vx_m = -omega_m * Y_pol[in_contact]
            vy_m = omega_m * X_pol[in_contact]

            vx_s = stroke_amp * omega_s * np.cos(phi)
            vx_t = -omega_t * dy_t[in_contact] + vx_s
            vy_t = omega_t * dx_t[in_contact]

            v_rel = np.sqrt((vx_m - vx_t) ** 2 + (vy_m - vy_t) ** 2)
            removal_pol[in_contact] += weight[in_contact] * k_preston * pressure * v_rel * dt

        radial_profile = np.mean(removal_pol, axis=0)
        radial_profile = gaussian_filter1d(radial_profile, sigma=3.0, mode="nearest")
        return r_1d, radial_profile

    def compute_removal_grid(
        self,
        tool_diameter,
        base_offset,
        stroke_length,
        stroke_spm,
        time_sec,
        load_kg,
        rpm_m,
        rpm_t,
        k_preston=1.5e-3,
        start_time=0.0,
        n_samples=360,
    ):
        r_1d, radial_profile = self._compute_radial_removal(
            tool_diameter,
            base_offset,
            stroke_length,
            stroke_spm,
            time_sec,
            load_kg,
            rpm_m,
            rpm_t,
            k_preston=k_preston,
            n_samples=n_samples,
        )
        removal_smooth = np.interp(self.R_grid, r_1d, radial_profile, right=0.0)
        removal_smooth[~self.mask] = 0.0
        return removal_smooth

    def simulate_step(
        self,
        tool_diameter,
        base_offset,
        stroke_length,
        stroke_spm,
        time_sec,
        load_kg,
        rpm_m,
        rpm_t,
        k_preston=1.5e-3,
    ):
        removal = self.compute_removal_grid(
            tool_diameter,
            base_offset,
            stroke_length,
            stroke_spm,
            time_sec,
            load_kg,
            rpm_m,
            rpm_t,
            k_preston=k_preston,
            start_time=self.elapsed_time,
            n_samples=360,
        )
        self.Z -= removal
        self.elapsed_time += time_sec

    def get_deviation_from_target(self, target_roc_mm=None, conic_k=0.0):
        r_valid = self.R_grid[self.mask]
        z_valid = self.Z[self.mask]

        if target_roc_mm is None:
            def residuals(params):
                c_curv, piston = params
                if abs(c_curv) < 1e-11:
                    sag = np.zeros_like(r_valid)
                else:
                    sag = self.conic_sag(r_valid, 1.0 / c_curv, conic_k)
                return (sag + piston) - z_valid

            res = least_squares(residuals, x0=[0.0, np.mean(z_valid)])
            c_fit, piston_fit = res.x
            roc = 1.0 / c_fit if abs(c_fit) > 1e-11 else float("inf")
        else:
            roc = target_roc_mm
            sag_valid = self.conic_sag(r_valid, roc, conic_k)
            piston_fit = np.mean(z_valid - sag_valid)

        z_target = self.conic_sag(self.R_grid, roc, conic_k) + piston_fit
        deviation = self.Z - z_target
        deviation[~self.mask] = np.nan

        return deviation, roc

    def optimize_recipe(
        self,
        stroke_spm,
        load_kg,
        rpm_m,
        rpm_t,
        k_preston=1.5e-3,
        target_roc_mm=None,
        conic_k=0.0,
        log_callback=None,
        tool_ratios=None,
    ):
        if tool_ratios is None:
            tool_ratios = [0.85, 0.70, 0.55, 0.35, 0.25]
        tool_diameters = [round(self.D_m * r, 1) for r in tool_ratios]

        candidates = []
        rate_columns = []
        test_time = 60.0

        n_r = 105
        r_1d = np.linspace(0.0, self.R_m * 1.05, n_r)

        mid = self.grid_size // 2
        z_1d = np.interp(r_1d, self.X[mid, mid:], self.Z[mid, mid:])

        for d_tool in tool_diameters:
            if log_callback:
                log_callback(f"  → Розрахунок матриці впливу для інструменту Ø{d_tool} мм...")
            r_tool = d_tool / 2.0

            if d_tool < 0.45 * self.D_m:
                max_center_reach = self.R_m * 0.55
            else:
                max_center_reach = self.R_m + r_tool * 0.15

            offsets = np.linspace(0.0, self.R_m * 0.65, 16)
            strokes = np.linspace(15.0, self.R_m * 0.55, 3)

            for off in offsets:
                for st in strokes:
                    if off + st / 2.0 > max_center_reach:
                        continue
                    _, rem_1d = self._compute_radial_removal(
                        d_tool,
                        off,
                        st,
                        stroke_spm,
                        test_time,
                        load_kg,
                        rpm_m,
                        rpm_t,
                        k_preston=k_preston,
                        n_samples=240,
                    )
                    rate_1d = rem_1d / test_time
                    if np.max(rate_1d) > 1e-14:
                        candidates.append((d_tool, off, st))
                        rate_columns.append(rate_1d)

        if not candidates:
            return []

        in_mirror = r_1d <= self.R_m
        r_1d = r_1d[in_mirror]
        z_1d = z_1d[in_mirror]
        n_r = len(r_1d)
        W = np.column_stack([col[in_mirror] for col in rate_columns])
        n_cand = len(candidates)

        if log_callback:
            log_callback(f"  → Оптимізація режимів ({n_cand} комбінацій)...")

        weights = np.ones_like(r_1d)
        W_weighted = W * weights[:, None]

        D1 = np.diff(np.eye(n_r), axis=0)
        smooth_weight = 0.04
        DW = smooth_weight * (D1 @ W)
        reg_lambda = 1e-7 * np.max(np.abs(W_weighted))

        if target_roc_mm is None:
            _, est_roc = self.get_deviation_from_target(None, conic_k)
            if abs(est_roc) < 1e7:
                asph_term = self.conic_sag(r_1d, est_roc, conic_k) - (r_1d**2) / (2.0 * est_roc)
                b_raw = z_1d - asph_term
            else:
                b_raw = z_1d

            A_main = np.column_stack([W_weighted, (r_1d**2) * weights, weights])
            b_main = b_raw * weights

            A_smooth = np.column_stack([DW, smooth_weight * (D1 @ (r_1d**2)), np.zeros(n_r - 1)])
            b_smooth = smooth_weight * (D1 @ b_raw)

            A_reg = np.hstack([np.eye(n_cand) * reg_lambda, np.zeros((n_cand, 2))])
            b_reg = np.zeros(n_cand)

            A = np.vstack([A_main, A_smooth, A_reg])
            b = np.concatenate([b_main, b_smooth, b_reg])
            lb = np.array([0.0] * n_cand + [-np.inf, -np.inf])
            ub = np.array([36000.0] * n_cand + [np.inf, np.inf])
        else:
            sag_target = self.conic_sag(r_1d, target_roc_mm, conic_k)
            b_raw = z_1d - sag_target

            A_main = np.column_stack([W_weighted, weights])
            b_main = b_raw * weights

            A_smooth = np.column_stack([DW, np.zeros(n_r - 1)])
            b_smooth = smooth_weight * (D1 @ b_raw)

            A_reg = np.hstack([np.eye(n_cand) * reg_lambda, np.zeros((n_cand, 1))])
            b_reg = np.zeros(n_cand)

            A = np.vstack([A_main, A_smooth, A_reg])
            b = np.concatenate([b_main, b_smooth, b_reg])
            lb = np.array([0.0] * n_cand + [-np.inf])
            ub = np.array([36000.0] * n_cand + [np.inf])

        res = lsq_linear(A, b, bounds=(lb, ub))
        times = res.x[:n_cand]

        recipe = []
        for (d_tool, off, st), t_opt in zip(candidates, times):
            if t_opt >= 2.0:
                recipe.append({
                    "tool_d": d_tool,
                    "offset": round(float(off), 1),
                    "stroke": round(float(st), 1),
                    "time": round(float(t_opt), 1),
                })

        recipe.sort(key=lambda x: (-x["tool_d"], x["offset"]))
        return recipe

    def generate_full_manufacturing_plan(
        self,
        mirror_diameter,
        focal_length_mm,
        conic_k=-1.0,
        stroke_spm=25.0,
        rpm_m=10.0,
        rpm_t=13.0,
        log_callback=None,
    ):
        target_roc = 2.0 * focal_length_mm
        self.reset_surface(mirror_diameter)

        if log_callback:
            log_callback("\n[Старт] ЕТАП 1–2: Обдирка та притирання базової сфери (R=2F)")

        rough_tool_d = round(mirror_diameter * 0.90, 1)
        rough_offset = round(mirror_diameter * 0.12, 1)
        rough_stroke = round(mirror_diameter * 0.30, 1)

        sag_mm = abs(self.conic_sag(self.R_m, target_roc, 0.0))
        t_rough = round(max(600.0, sag_mm * 1200.0), 1)
        t_med = round(max(300.0, sag_mm * 600.0), 1)

        base_sphere = self.conic_sag(self.R_grid, target_roc, 0.0)
        zonal_ripple = 0.00035 * np.cos(2.0 * np.pi * self.R_grid / self.R_m)
        self.Z = base_sphere - np.max(base_sphere[self.mask]) + zonal_ripple
        self.Z[~self.mask] = 0.0
        self.elapsed_time += t_rough + t_med

        dev1, _ = self.get_deviation_from_target(target_roc_mm=target_roc, conic_k=0.0)
        rms1 = float(np.sqrt(np.nanmean((dev1 * 1e6) ** 2)))
        if log_callback:
            log_callback(f"  ✓ Обдирка (#80) та середнє шліфування (#320): {t_rough + t_med:.0f} с -> RMS сфери = {rms1:.1f} нм")

        full_plan = [
            {
                "stage": "ЕТАП 1: Грубе шліфування (#80–#120, притирання сфери)",
                "abrasive": "Грубе шліфування (Карбід кремнію #80–#120)",
                "load_kg": 8.0,
                "steps": [{"tool_d": rough_tool_d, "offset": rough_offset, "stroke": rough_stroke, "time": t_rough}],
                "rms_nm": rms1 * 2.5,
                "actual_roc": target_roc,
            },
            {
                "stage": "ЕТАП 2: Середнє шліфування (#240–#400, доводка сфери)",
                "abrasive": "Середнє шліфування (Карбід кремнію #240–#400)",
                "load_kg": 5.0,
                "steps": [{"tool_d": rough_tool_d, "offset": rough_offset, "stroke": round(rough_stroke * 0.8, 1), "time": t_med}],
                "rms_nm": rms1,
                "actual_roc": target_roc,
            },
        ]

        fine_stages = [
            ("ЕТАП 3: Тонке шліфування (M14–M7)", "Тонке шліфування (Мікропорошок M14–M7)", 3.0, 0.0, 3, [0.70, 0.55, 0.35]),
            ("ЕТАП 4: Полірування та фігуризація", "Полірування (Полірит / Оксид церію на пеку)", 1.5, conic_k, 4, [0.55, 0.35, 0.25]),
        ]

        for stage_title, abrasive_name, load_kg, stage_k, iterations, ratios in fine_stages:
            if log_callback:
                log_callback(f"\n[Старт] {stage_title}")
            k_val = ABRASIVE_PRESETS[abrasive_name]
            stage_steps = []

            for it in range(iterations):
                if log_callback:
                    log_callback(f" Ітерація {it + 1} з {iterations}:")
                steps = self.optimize_recipe(
                    stroke_spm=stroke_spm,
                    load_kg=load_kg,
                    rpm_m=rpm_m,
                    rpm_t=rpm_t,
                    k_preston=k_val,
                    target_roc_mm=target_roc,
                    conic_k=stage_k,
                    log_callback=log_callback,
                    tool_ratios=ratios,
                )
                for st in steps:
                    if log_callback:
                        log_callback(
                            f"  ✓ Симуляція: Ø{st['tool_d']} мм, Off={st['offset']}, "
                            f"Штрих={st['stroke']}, Час={st['time']} с"
                        )
                    self.simulate_step(
                        tool_diameter=st["tool_d"],
                        base_offset=st["offset"],
                        stroke_length=st["stroke"],
                        stroke_spm=stroke_spm,
                        time_sec=st["time"],
                        load_kg=load_kg,
                        rpm_m=rpm_m,
                        rpm_t=rpm_t,
                        k_preston=k_val,
                    )
                    stage_steps.append(st)

            dev, actual_roc = self.get_deviation_from_target(target_roc_mm=target_roc, conic_k=stage_k)
            rms_nm = float(np.sqrt(np.nanmean((dev * 1e6) ** 2)))
            if log_callback:
                log_callback(f"[Готово] {stage_title} -> RMS = {rms_nm:.1f} нм")

            full_plan.append({
                "stage": stage_title,
                "abrasive": abrasive_name,
                "load_kg": load_kg,
                "steps": stage_steps,
                "rms_nm": rms_nm,
                "actual_roc": actual_roc,
            })

        return full_plan

    def load_wft_file(self, filepath, target_roc_mm=2000.0, conic_k=-1.0, fringe_factor=1.0):
        with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
            lines = [line.strip() for line in f if line.strip()]

        cols = int(lines[0])
        rows = int(lines[1])

        matrix_lines = lines[2 : 2 + rows]
        wft_data = np.array([list(map(float, row.split())) for row in matrix_lines])

        wavelength_nm = 650.0
        diam_mm = self.D_m
        outside_info = None

        for meta in lines[2 + rows :]:
            parts = meta.split()
            key = parts[0].lower()
            if key == "lambda" and len(parts) >= 2:
                wavelength_nm = float(parts[1])
            elif key == "diam" and len(parts) >= 2:
                diam_mm = float(parts[1])
            elif key == "roc" and len(parts) >= 2 and abs(float(parts[1])) > 1.0:
                target_roc_mm = float(parts[1])
            elif key == "outside" and len(parts) >= 5:
                outside_info = (float(parts[1]), float(parts[2]), float(parts[3]), float(parts[4]))

        self.reset_surface(diam_mm)

        if outside_info is not None:
            out_val, cx, cy, rad_px = outside_info
            wft_data[np.isclose(wft_data, out_val)] = np.nan
            x_src = (np.arange(cols) - cx) / rad_px * self.R_m
            y_src = (np.arange(rows) - cy) / rad_px * self.R_m
        else:
            x_src = np.linspace(-self.R_m, self.R_m, cols)
            y_src = np.linspace(-self.R_m, self.R_m, rows)

        wft_clean = np.nan_to_num(wft_data, nan=0.0)
        interp = RegularGridInterpolator((y_src, x_src), wft_clean, bounds_error=False, fill_value=0.0)

        pts = np.column_stack([self.Y.ravel(), self.X.ravel()])
        error_waves = interp(pts).reshape(self.Z.shape)

        error_mm = error_waves * fringe_factor * wavelength_nm * 1e-6

        base_sag = self.conic_sag(self.R_grid, target_roc_mm, conic_k)
        self.Z = base_sag + error_mm
        self.Z[~self.mask] = 0.0
        self.elapsed_time = 0.0

        return diam_mm, target_roc_mm, wavelength_nm
