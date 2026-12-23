"""
Multi-Writer — StatLens: Statistical, Econometric & Biostatistics Engine
==============================================================================
Module:       multi_writer.data_studio.stat_engine
Layer:        Data Studio — StatLens
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib (math, random, typing, dataclasses); internal
              `dataset`, `math_prog`; optional `scipy.stats`

Purpose:
    Provides StatLens's offline pure-Python statistical computing suite:
    exact probability distributions (`StatDistributions`), OLS/ANOVA/t-tests,
    HC1 robust regression, Six Sigma/PCA, financial formulas, non-parametric
    tests, Clopper-Pearson exact CIs, BH/Bonferroni FDR adjustment, IRLS
    logistic/Poisson GLMs, Kaplan-Meier survival, log-rank, VIF, bootstrap
    CIs, and ROC/PR calibration.

Security & Rootless Invariants:
    - Strictly offline numerical execution with modified Lentz continued-
      fraction convergence guards (`fpmin=1e-300`), paired NaN/Inf filtering,
      Levenberg-Marquardt ridge fallback, zero dynamic code evaluation, and
      zero GUI imports.

Key Exports:
    - `StatDistributions`, `LinearRegressionResult`, `RLibrary`, `ExcelEngine`,
      `StataEngine`, `StatisticaEngine`
    - `mann_whitney_u`, `wilcoxon_signed_rank`, `kruskal_wallis`,
      `fisher_exact_2x2`, `clopper_pearson_ci`, `adjust_pvalues`,
      `logistic_regression_irls`, `poisson_regression_irls`, `kaplan_meier`,
      `log_rank_test`
"""

import math
from typing import List, Dict, Any, Optional, Tuple, Callable, Union
from dataclasses import dataclass, field

from ..core.logging_utils import get_logger, log_suppressed
from .dataset import TabularDataset
from .math_prog import MatrixEngine, SimplexLPSolver, OptimizeEngine

_logger = get_logger("data_studio.stat_engine")


# ==============================================================================
# 1. Statistical Distributions & Special Functions (Approximations)
# ==============================================================================

class StatDistributions:
    """Standard statistical distribution functions (Normal, Student-t, F, Chi-Square)."""

    @staticmethod
    def erf(x: float) -> float:
        """Exact error function erf(x) via Python standard library math.erf."""
        return math.erf(x)

    @classmethod
    def pnorm(cls, q: float, mean: float = 0.0, sd: float = 1.0) -> float:
        """Cumulative distribution function for Normal(mean, sd)."""
        if sd <= 0:
            raise ValueError("Standard deviation must be positive")
        z = (q - mean) / sd
        return 0.5 * (1.0 + cls.erf(z / math.sqrt(2.0)))

    @classmethod
    def qnorm(cls, p: float, mean: float = 0.0, sd: float = 1.0) -> float:
        """Quantile function (inverse CDF) for Normal(mean, sd) via rational approximation."""
        if not (0.0 < p < 1.0):
            raise ValueError("Probability p must be in (0, 1)")
        # Beasley-Springer-Moro rational approximation: central region |p-0.5| < 0.42 uses a rational
        # quotient, while extreme tails switch to a Chebyshev-style polynomial in log(-log(r))
        a = [0, 2.50662823884, -18.61500062529, 41.39119773534, -25.44106049637]
        b = [0, -8.47351093090, 23.08336743743, -21.06224101826, 3.13082909833]
        c = [0.3374754822726147, 0.9761690190917186, 0.1607979714918209,
             0.0276438810338635, 0.0038405729373609, 0.0003951896511919,
             0.0000321767881768, 0.0000002888167364, 0.0000003960315187]
        y = p - 0.5
        if abs(y) < 0.42:
            r = y * y
            z = y * (((a[4] * r + a[3]) * r + a[2]) * r + a[1]) / ((((b[4] * r + b[3]) * r + b[2]) * r + b[1]) * r + 1.0)
        else:
            r = p if y < 0 else 1.0 - p
            s = math.log(-math.log(r))
            z = c[0] + s * (c[1] + s * (c[2] + s * (c[3] + s * (c[4] + s * (c[5] + s * (c[6] + s * (c[7] + s * c[8])))))))
            if y < 0:
                z = -z
        return mean + z * sd

    @staticmethod
    def _betacf(a: float, b: float, x: float, max_iter: int = 300, eps: float = 3e-14) -> float:
        """Modified Lentz's continued fraction for the regularized incomplete beta function."""
        # Floor tiny intermediate denominators at fpmin=1e-300 (Press et al., Numerical Recipes)
        # so zero pivots never trigger division-by-zero or subnormal underflow during CF evaluation
        fpmin = 1e-300
        qab = a + b
        qap = a + 1.0
        qam = a - 1.0
        c = 1.0
        d = 1.0 - qab * x / qap
        if abs(d) < fpmin:
            d = fpmin
        d = 1.0 / d
        h = d
        for m in range(1, max_iter + 1):
            m2 = 2 * m
            # Even step of the continued fraction recurrence
            aa = m * (b - m) * x / ((qam + m2) * (a + m2))
            d = 1.0 + aa * d
            if abs(d) < fpmin:
                d = fpmin
            c = 1.0 + aa / c
            if abs(c) < fpmin:
                c = fpmin
            d = 1.0 / d
            h *= d * c
            # Odd step of the continued fraction recurrence; stop once multiplicative delta -> 1
            aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
            d = 1.0 + aa * d
            if abs(d) < fpmin:
                d = fpmin
            c = 1.0 + aa / c
            if abs(c) < fpmin:
                c = fpmin
            d = 1.0 / d
            delta = d * c
            h *= delta
            if abs(delta - 1.0) < eps:
                break
        return h

    @classmethod
    def _betainc(cls, a: float, b: float, x: float) -> float:
        """Regularized incomplete beta function I_x(a, b) via Lentz's continued fraction."""
        if x <= 0.0:
            return 0.0
        if x >= 1.0:
            return 1.0
        # Compute prefactor in log-space via lgamma to avoid Gamma overflow on large df;
        # guard log_bt > -745 against IEEE-754 exp() underflow
        log_bt = (
            math.lgamma(a + b)
            - math.lgamma(a)
            - math.lgamma(b)
            + a * math.log(x)
            + b * math.log(1.0 - x)
        )
        bt = math.exp(log_bt) if log_bt > -745.0 else 0.0
        # Use symmetry identity I_x(a, b) = 1 - I_{1-x}(b, a) above (a+1)/(a+b+2) for fast CF convergence
        if x < (a + 1.0) / (a + b + 2.0):
            res = bt * cls._betacf(a, b, x) / a
        else:
            res = 1.0 - bt * cls._betacf(b, a, 1.0 - x) / b
        return min(1.0, max(0.0, res))

    @staticmethod
    def _gammainc(a: float, x: float, max_iter: int = 500, eps: float = 3e-14) -> float:
        """Regularized lower incomplete gamma function P(a, x) via series and Lentz's CF."""
        if x <= 0.0:
            return 0.0
        if math.isinf(x):
            return 1.0
        log_pref = -x + a * math.log(x) - math.lgamma(a)
        # Split at x = a + 1: power series converges rapidly below the inflection point,
        # whereas modified Lentz's CF for upper tail Q(a, x) converges rapidly for x >= a + 1
        if x < a + 1.0:
            # Series expansion for P(a, x)
            ap = a
            term = 1.0 / a
            total = term
            for _ in range(1, max_iter + 1):
                ap += 1.0
                term *= x / ap
                total += term
                if abs(term) < abs(total) * eps:
                    break
            val = total * math.exp(log_pref) if log_pref > -745.0 else 0.0
            return min(1.0, max(0.0, val))
        # Modified Lentz's continued fraction for upper Q(a, x) = 1 - P(a, x)
        fpmin = 1e-300
        b = x + 1.0 - a
        c = 1.0 / fpmin
        d = 1.0 / b
        h = d
        for i in range(1, max_iter + 1):
            an = -i * (i - a)
            b += 2.0
            d = an * d + b
            if abs(d) < fpmin:
                d = fpmin
            c = b + an / c
            if abs(c) < fpmin:
                c = fpmin
            d = 1.0 / d
            delta = d * c
            h *= delta
            if abs(delta - 1.0) < eps:
                break
        q_val = (math.exp(log_pref) * h) if log_pref > -745.0 else 0.0
        return min(1.0, max(0.0, 1.0 - q_val))

    @classmethod
    def pt(cls, t: float, df: float) -> float:
        """Exact cumulative distribution function for Student's t-distribution."""
        if df <= 0:
            raise ValueError("Degrees of freedom must be positive")
        if math.isnan(t):
            return float("nan")
        if math.isinf(t):
            return 1.0 if t > 0 else 0.0
        if t == 0.0:
            return 0.5
        # For huge df (> 1e7), Student-t converges to N(0, 1) and avoids lgamma cancellation
        if df > 1e7:
            return cls.pnorm(t)
        # Exact identity mapping two-tailed Student-t probability onto regularized incomplete beta
        x = df / (df + t * t)
        ib = cls._betainc(df / 2.0, 0.5, x)
        return (1.0 - 0.5 * ib) if t > 0.0 else (0.5 * ib)

    @classmethod
    def pchisq(cls, q: float, df: float) -> float:
        """Exact cumulative distribution function for Chi-Square distribution."""
        if df <= 0:
            raise ValueError("Degrees of freedom must be positive")
        if math.isnan(q):
            return float("nan")
        if q <= 0.0:
            return 0.0
        if math.isinf(q):
            return 1.0
        return cls._gammainc(df / 2.0, q / 2.0)

    @classmethod
    def pf(cls, f: float, df1: float, df2: float) -> float:
        """Exact cumulative distribution function for F-distribution."""
        if df1 <= 0 or df2 <= 0:
            raise ValueError("Degrees of freedom must be positive")
        if math.isnan(f):
            return float("nan")
        if f <= 0.0:
            return 0.0
        if math.isinf(f):
            return 1.0
        x = (df1 * f) / (df1 * f + df2)
        return cls._betainc(df1 / 2.0, df2 / 2.0, x)


# ==============================================================================
# 2. R Statistics & Modeling Library (RLibrary)
# ==============================================================================

@dataclass
class LinearRegressionResult:
    formula: str
    coefficients: Dict[str, float]
    std_errors: Dict[str, float]
    t_values: Dict[str, float]
    p_values: Dict[str, float]
    r_squared: float
    adj_r_squared: float
    f_statistic: float
    f_p_value: float
    residual_std_error: float
    df_residuals: int
    n_obs: int

    def __getitem__(self, key: str) -> Any:
        if key == "robust_se":
            return self.std_errors
        if key == "vcetype":
            return "Robust (HC1)" if "Robust" in self.formula else "OLS"
        return getattr(self, key)

    def __contains__(self, key: str) -> bool:
        return key in {"robust_se", "vcetype"} or hasattr(self, key)

    def summary(self) -> str:
        lines = [
            "================================================================================",
            f"Linear Regression Model: {self.formula}",
            "================================================================================",
            f"Residuals Standard Error: {self.residual_std_error:.4f} on {self.df_residuals} degrees of freedom",
            f"Multiple R-squared: {self.r_squared:.4f},  Adjusted R-squared: {self.adj_r_squared:.4f}",
            f"F-statistic: {self.f_statistic:.4f} on {len(self.coefficients) - 1} and {self.df_residuals} DF, p-value: {self.f_p_value:.4e}",
            "--------------------------------------------------------------------------------",
            f"{'Variable':<18} {'Estimate':>12} {'Std. Error':>12} {'t value':>10} {'Pr(>|t|)':>12} {'Signif':>6}",
            "--------------------------------------------------------------------------------"
        ]
        for var, coef in self.coefficients.items():
            se = self.std_errors.get(var, 0.0)
            t = self.t_values.get(var, 0.0)
            p = self.p_values.get(var, 1.0)
            sig = "***" if p < 0.001 else "**" if p < 0.01 else "*" if p < 0.05 else "." if p < 0.1 else ""
            lines.append(f"{var:<18} {coef:>12.4f} {se:>12.4f} {t:>10.3f} {p:>12.4e} {sig:>6}")
        lines.append("--------------------------------------------------------------------------------")
        lines.append("Signif. codes:  0 '***' 0.001 '**' 0.01 '*' 0.05 '.' 0.1 ' ' 1")
        return "\n".join(lines)


class RLibrary:
    """Emulates R's stats package, regression, hypothesis tests, and formula engine."""

    @staticmethod
    def lm(formula: str, dataset: Any) -> LinearRegressionResult:
        """
        Fits linear regression model using R formula syntax: 'y ~ x1 + x2'.
        Calculates OLS coefficients, standard errors, t-tests, R^2, and F-statistic.
        """
        if isinstance(dataset, dict):
            cols = list(dataset.keys())
            n_rows = len(dataset[cols[0]]) if cols else 0
            rows = [[dataset[c][r] for c in cols] for r in range(n_rows)]
            dataset = TabularDataset(name="data", columns=cols, rows=rows)

        parts = formula.split("~")
        if len(parts) != 2:
            raise ValueError(f"Invalid formula: '{formula}'. Expected 'y ~ x1 + x2'")
        y_col = parts[0].strip()
        x_terms = [t.strip() for t in parts[1].split("+") if t.strip()]

        # Collect clean finite observations (guards None, bool subclassing int, NaN, Inf, and ragged rows)
        valid_rows = []
        for r in dataset.rows:
            row_dict = {dataset.columns[i]: (r[i] if i < len(r) else None) for i in range(len(dataset.columns))}
            try:
                raw_y = row_dict[y_col]
                if raw_y is None or isinstance(raw_y, bool):
                    continue
                y_val = float(raw_y)
                if not math.isfinite(y_val):
                    continue
                x_vals = []
                valid_x = True
                for c in x_terms:
                    raw_x = row_dict[c]
                    if raw_x is None or isinstance(raw_x, bool):
                        valid_x = False
                        break
                    xv = float(raw_x)
                    if not math.isfinite(xv):
                        valid_x = False
                        break
                    x_vals.append(xv)
                if valid_x:
                    valid_rows.append((y_val, x_vals))
            except (ValueError, TypeError, KeyError):
                continue

        n = len(valid_rows)
        p = len(x_terms)  # number of predictors
        if n <= p + 1:
            raise ValueError(f"Insufficient observations (n={n}) for {p} predictors")

        # Design matrix X (with intercept) and vector Y
        y_vec = [r[0] for r in valid_rows]
        x_mat = [[1.0] + r[1] for r in valid_rows]

        # OLS: beta = (X^T X)^(-1) X^T y
        xt = MatrixEngine.transpose(x_mat)
        xtx = MatrixEngine.matmul(xt, x_mat)
        xtx_inv = MatrixEngine.inverse(xtx)
        xty = MatrixEngine.mat_vec_mul(xt, y_vec)
        beta = MatrixEngine.mat_vec_mul(xtx_inv, xty)

        # Fitted values and residuals
        y_mean = sum(y_vec) / n
        tss = sum((y - y_mean) ** 2 for y in y_vec)
        residuals = []
        for i in range(n):
            y_hat = sum(x_mat[i][j] * beta[j] for j in range(p + 1))
            residuals.append(y_vec[i] - y_hat)

        rss = sum(e * e for e in residuals)
        df_res = n - p - 1
        # Snap floating-point noise on exact noiseless linear fits (e.g. y = 2x + 1) to rss = 0.0
        # so R^2 == 1.0 and F/t statistics transition cleanly to +/-inf without spurious finite p-values
        perfect_fit = rss <= 1e-24 * max(1.0, tss)
        if perfect_fit:
            rss = 0.0
        sigma_sq = rss / df_res if df_res > 0 else 0.0
        rse = math.sqrt(sigma_sq)

        r_sq = 1.0 - (rss / tss) if tss > 0 else (1.0 if perfect_fit else 0.0)
        adj_r_sq = 1.0 - ((rss / df_res) / (tss / (n - 1))) if tss > 0 and n > 1 else (1.0 if perfect_fit else 0.0)

        # F-statistic (handle perfect-fit zero-RSS cleanly: inf if model explains variance, else 0)
        mss = max(0.0, tss - rss)
        if p > 0 and df_res > 0:
            if perfect_fit:
                if mss > 1e-24:
                    f_stat = float("inf")
                    f_pval = 0.0
                else:
                    f_stat = 0.0
                    f_pval = 1.0
            else:
                f_stat = (mss / p) / (rss / df_res)
                f_pval = max(0.0, 1.0 - StatDistributions.pf(f_stat, p, df_res))
        else:
            f_stat = 0.0
            f_pval = 1.0

        # Standard errors and t-values
        names = ["(Intercept)"] + x_terms
        coef_dict = {names[j]: beta[j] for j in range(p + 1)}
        se_dict = {}
        t_dict = {}
        p_dict = {}

        for j in range(p + 1):
            var_beta = sigma_sq * xtx_inv[j][j]
            se = math.sqrt(max(0.0, var_beta))
            se_dict[names[j]] = se
            # Perfect-fit zero-SE guard: avoid 0/0 or beta/0 division errors
            if se <= 1e-15:
                if abs(beta[j]) > 1e-12:
                    t_val = math.copysign(float("inf"), beta[j])
                    pval = 0.0
                else:
                    t_val = 0.0
                    pval = 1.0
            else:
                t_val = beta[j] / se
                pval = 2.0 * (1.0 - StatDistributions.pt(abs(t_val), df_res))
            t_dict[names[j]] = t_val
            p_dict[names[j]] = min(1.0, max(0.0, pval))

        return LinearRegressionResult(
            formula=formula,
            coefficients=coef_dict,
            std_errors=se_dict,
            t_values=t_dict,
            p_values=p_dict,
            r_squared=r_sq,
            adj_r_squared=adj_r_sq,
            f_statistic=f_stat,
            f_p_value=f_pval,
            residual_std_error=rse,
            df_residuals=df_res,
            n_obs=n
        )

    @staticmethod
    def t_test(x: List[float], y: Optional[List[float]] = None, mu: float = 0.0, paired: bool = False) -> Dict[str, Any]:
        """Student's t-test (One-sample, Two-sample Welch's, or Paired)."""
        def _clean_single(seq: List[Any]) -> List[float]:
            out = []
            for v in seq:
                if v is None or isinstance(v, bool):
                    continue
                try:
                    fv = float(v)
                    if math.isfinite(fv):
                        out.append(fv)
                except (ValueError, TypeError):
                    continue
            return out

        if y is not None and paired:
            # Verify raw lengths before filtering and drop None/bool/non-finite entries pairwise
            # so a missing observation in one arm always drops its matched partner
            if len(x) != len(y):
                raise ValueError("Paired t-test requires equal sample sizes")
            diffs = []
            for vx, vy in zip(x, y):
                if vx is None or vy is None or isinstance(vx, bool) or isinstance(vy, bool):
                    continue
                try:
                    fx = float(vx)
                    fy = float(vy)
                except (ValueError, TypeError):
                    continue
                if math.isfinite(fx) and math.isfinite(fy):
                    diffs.append(fx - fy)
            if len(diffs) < 2:
                raise ValueError("Paired t-test requires at least 2 complete pairs")
            # Paired t-test reduces identically to a one-sample t-test on pairwise differences
            res = RLibrary.t_test(diffs, mu=mu)
            res["test"] = "Paired t-test"
            res["mean_difference"] = res["mean"]
            return res

        if isinstance(mu, bool) or mu is None:
            raise ValueError(f"t_test null mean mu must be a finite number, got {mu!r}")
        try:
            mu_f = float(mu)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"t_test null mean mu must be a finite number, got {mu!r}") from exc
        if not math.isfinite(mu_f):
            raise ValueError(f"t_test null mean mu must be finite, got {mu!r}")
        mu = mu_f

        def _safe_var(vals: List[float], mean_v: float) -> float:
            # Scaled sum of squares prevents OverflowError on extreme values like [1e308, -1e308].
            scale = max((abs(v - mean_v) for v in vals), default=0.0)
            if scale == 0.0:
                return 0.0
            if not math.isfinite(scale):
                return float("inf")
            ss_scaled = sum(((v - mean_v) / scale) ** 2 for v in vals)
            return (scale * scale) * (ss_scaled / (len(vals) - 1))

        def _clamp_prob(p: float) -> float:
            if not math.isfinite(p):
                raise ValueError(f"Computed non-finite p-value: {p!r}")
            return min(1.0, max(0.0, p))

        x_clean = _clean_single(x)
        n_x = len(x_clean)
        if n_x < 2:
            raise ValueError("Sample x must have at least 2 observations")

        mean_x = sum(x_clean) / n_x
        var_x = _safe_var(x_clean, mean_x)

        if y is None:
            # One-sample t-test
            se = math.sqrt(var_x / n_x) if math.isfinite(var_x) else float("inf")
            diff = mean_x - mu
            df = n_x - 1
            if se <= 1e-15:
                if abs(diff) <= 1e-15:
                    t_stat, p_val = 0.0, 1.0
                else:
                    t_stat, p_val = math.copysign(float("inf"), diff), 0.0
            else:
                t_stat = diff / se
                p_val = 2.0 * (1.0 - StatDistributions.pt(abs(t_stat), df))
            return {
                "test": "One Sample t-test",
                "t_statistic": t_stat,
                "df": df,
                "p_value": _clamp_prob(p_val),
                "mean": mean_x,
                "mu": mu
            }

        y_clean = _clean_single(y)
        n_y = len(y_clean)
        if n_y < 2:
            raise ValueError("Sample y must have at least 2 observations")
        mean_y = sum(y_clean) / n_y
        var_y = _safe_var(y_clean, mean_y)

        # Welch's Two-Sample t-test (unequal variance)
        se = math.sqrt(var_x / n_x + var_y / n_y)
        diff = mean_x - mean_y - mu
        # Welch-Satterthwaite degrees of freedom
        num = (var_x / n_x + var_y / n_y) ** 2
        den = ((var_x / n_x) ** 2) / (n_x - 1) + ((var_y / n_y) ** 2) / (n_y - 1)
        df = num / den if den > 0 else n_x + n_y - 2
        if se <= 1e-15:
            if abs(diff) <= 1e-15:
                t_stat, p_val = 0.0, 1.0
            else:
                t_stat, p_val = math.copysign(float("inf"), diff), 0.0
        else:
            t_stat = diff / se
            p_val = 2.0 * (1.0 - StatDistributions.pt(abs(t_stat), df))

        return {
            "test": "Welch Two Sample t-test",
            "t_statistic": t_stat,
            "df": df,
            "p_value": _clamp_prob(p_val),
            "mean_x": mean_x,
            "mean_y": mean_y,
            "mean_difference": mean_x - mean_y
        }

    @staticmethod
    def anova_oneway(*groups: Any) -> Dict[str, Any]:
        """One-way Analysis of Variance (ANOVA). Accepts either *groups or a list of groups."""
        if len(groups) == 1 and isinstance(groups[0], (list, tuple)) and groups[0] and isinstance(groups[0][0], (list, tuple)):
            target_groups = groups[0]
        else:
            target_groups = groups
        clean_groups = []
        for g in target_groups:
            cg = []
            for v in g:
                if v is None or isinstance(v, bool):
                    continue
                try:
                    fv = float(v)
                    if math.isfinite(fv):
                        cg.append(fv)
                except (ValueError, TypeError):
                    continue
            if cg:
                clean_groups.append(cg)
        k = len(clean_groups)
        n_total = sum(len(g) for g in clean_groups)
        if k < 2 or n_total <= k:
            raise ValueError("ANOVA requires at least 2 non-empty groups and more observations than groups")
        all_vals = [v for g in clean_groups for v in g]
        grand_mean = sum(all_vals) / n_total

        ss_between = sum(len(g) * ((sum(g) / len(g)) - grand_mean) ** 2 for g in clean_groups)
        ss_within = sum(sum((v - (sum(g) / len(g))) ** 2 for v in g) for g in clean_groups)

        df_between = k - 1
        df_within = n_total - k
        ms_between = ss_between / df_between if df_between > 0 else 0.0
        ms_within = ss_within / df_within if df_within > 0 else 0.0

        # Guard zero within-group variance so identical groups yield F=0, distinct constant groups yield F=inf
        if ms_within <= 1e-24:
            if ms_between > 1e-24:
                f_stat, p_val = float("inf"), 0.0
            else:
                f_stat, p_val = 0.0, 1.0
        else:
            f_stat = ms_between / ms_within
            p_val = max(0.0, 1.0 - StatDistributions.pf(f_stat, df_between, df_within))

        return {
            "ss_between": ss_between,
            "df_between": df_between,
            "ms_between": ms_between,
            "ss_within": ss_within,
            "df_within": df_within,
            "ms_within": ms_within,
            "f_statistic": f_stat,
            "p_value": p_val
        }

    aov = anova_oneway

    @staticmethod
    def cor_test(x: List[float], y: List[float]) -> Dict[str, Any]:
        """Pearson correlation coefficient test with t-test and p-value."""
        pairs = []
        for i in range(min(len(x), len(y))):
            xi, yi = x[i], y[i]
            if xi is None or yi is None or isinstance(xi, bool) or isinstance(yi, bool):
                continue
            try:
                fx, fy = float(xi), float(yi)
            except (TypeError, ValueError):
                continue
            if math.isfinite(fx) and math.isfinite(fy):
                pairs.append((fx, fy))
        n = len(pairs)
        if n < 3:
            raise ValueError("Need at least 3 finite pairs for correlation test")
        xs = [p[0] for p in pairs]
        ys = [p[1] for p in pairs]
        mx = sum(xs) / n
        my = sum(ys) / n
        cov = sum((xs[i] - mx) * (ys[i] - my) for i in range(n))
        var_x = sum((xs[i] - mx) ** 2 for i in range(n))
        var_y = sum((ys[i] - my) ** 2 for i in range(n))

        r = cov / math.sqrt(var_x * var_y) if var_x > 0 and var_y > 0 else 0.0
        df = n - 2
        # Guard |r| == 1 against division by zero in sqrt(df / (1 - r^2))
        if abs(r) >= 1.0 - 1e-12:
            t_stat = math.copysign(float('inf'), r)
            p_val = 0.0
        else:
            t_stat = r * math.sqrt(df / (1.0 - r * r))
            p_val = 2.0 * max(0.0, 1.0 - StatDistributions.pt(abs(t_stat), df))

        return {"r": r, "t_statistic": t_stat, "df": df, "p_value": p_val, "n": n}


# ==============================================================================
# 3. Excel Function & Pivot Engine (ExcelEngine)
# ==============================================================================

class ExcelEngine:
    """Comprehensive Excel formula replication (lookup, financial, logical, aggregation)."""

    @staticmethod
    def VLOOKUP(lookup_val: Any, table: List[List[Any]], col_index: int, exact_match: bool = True) -> Any:
        """Excel VLOOKUP implementation."""
        if isinstance(col_index, bool) or col_index is None:
            return None
        try:
            col_i = int(col_index)
        except (TypeError, ValueError, OverflowError):
            return None
        if col_i < 1:
            return None
        col_idx = col_i - 1  # 1-indexed to 0-indexed
        for row in table:
            if not row:
                continue
            if exact_match and str(row[0]).strip().lower() == str(lookup_val).strip().lower():
                return row[col_idx] if col_idx < len(row) else None
        return None

    @staticmethod
    def INDEX_MATCH(lookup_val: Any, lookup_col: List[Any], result_col: List[Any]) -> Any:
        """Excel INDEX(result_col, MATCH(lookup_val, lookup_col, 0))."""
        for i, val in enumerate(lookup_col):
            if str(val).strip().lower() == str(lookup_val).strip().lower():
                return result_col[i] if i < len(result_col) else None
        return None

    @staticmethod
    def COUNTIF(values: List[Any], condition: Union[Any, Callable[[Any], bool]]) -> int:
        if callable(condition):
            return sum(1 for v in values if condition(v))
        return sum(1 for v in values if str(v) == str(condition))

    @staticmethod
    def SUMIF(criteria_range: List[Any], condition: Any, sum_range: Optional[List[float]] = None) -> float:
        if sum_range is None:
            sum_range = [float(v) for v in criteria_range]
        total = 0.0
        for i in range(min(len(criteria_range), len(sum_range))):
            match = condition(criteria_range[i]) if callable(condition) else (str(criteria_range[i]) == str(condition))
            if match:
                try:
                    total += float(sum_range[i])
                except (ValueError, TypeError) as exc:
                    log_suppressed(_logger, "Skipping non-numeric value in ExcelEngine.SUMIF", exc)
        return total

    @staticmethod
    def PMT(
        rate: float,
        nper: int,
        pv: float,
        fv: float = 0.0,
        end_period: bool = True,
        *,
        signed: bool = False,
    ) -> float:
        """
        Calculates periodic loan payment (Excel PMT).

        Sign convention:
            - Default ``signed=False`` returns the positive payment magnitude (``abs(pmt)``),
              matching retail loan calculator displays and existing Data Studio tests.
            - Pass ``signed=True`` to match Excel / ``CalcWorkbook`` signed cashflow semantics
              (negative outflow for positive present value ``pv``).
        """
        if nper <= 0:
            raise ValueError("Number of periods (nper) must be positive")
        if rate == 0:
            raw_pmt = -(pv + fv) / nper
        else:
            pvif = (1.0 + rate) ** nper
            if pvif == 1.0:
                raise ValueError("Invalid rate/nper combination causing zero annuity factor")
            raw_pmt = -(rate / (pvif - 1.0)) * (pv * pvif + fv)
            if not end_period:
                raw_pmt /= (1.0 + rate)
        return raw_pmt if signed else abs(raw_pmt)

    @staticmethod
    def NPV(
        rate: float,
        *values: Any,
        discount_initial: Optional[bool] = None,
        **kwargs,
    ) -> float:
        """
        Calculates Net Present Value.

        Cashflow timing convention:
            - Default ``discount_initial=None`` preserves financial project-valuation ergonomics:
              when ``flows[0] < 0`` it is treated as an undiscounted ``t=0`` initial outlay and
              subsequent flows are discounted from ``t=1``; otherwise all flows discount from ``t=1``.
            - Pass ``discount_initial=True`` to strictly match Excel / ``CalcWorkbook`` ``=NPV()``
              semantics (every cashflow discounted starting at ``t=1``).
            - Pass ``discount_initial=False`` to always keep ``flows[0]`` undiscounted at ``t=0``.
        """
        if rate <= -1.0:
            raise ValueError("Discount rate must be greater than -1.0")
        if "cash_flows" in kwargs:
            flows = list(kwargs["cash_flows"])
        elif values and isinstance(values[0], (list, tuple)):
            flows = list(values[0])
        else:
            flows = list(values)
        if not flows:
            return 0.0
        treat_first_as_t0 = (flows[0] < 0) if discount_initial is None else (not discount_initial)
        if treat_first_as_t0:
            return flows[0] + sum(val / ((1.0 + rate) ** i) for i, val in enumerate(flows[1:], 1))
        return sum(val / ((1.0 + rate) ** (i + 1)) for i, val in enumerate(flows))

    @staticmethod
    def IRR(values: Any = None, guess: float = 0.1, **kwargs) -> float:
        """Internal Rate of Return (Excel IRR) via Newton-Raphson."""
        if "cash_flows" in kwargs:
            flows = kwargs["cash_flows"]
        elif values is not None and isinstance(values, (list, tuple)):
            flows = list(values)
        else:
            flows = []
        def npv_func(r):
            return sum(v / ((1.0 + r) ** i) for i, v in enumerate(flows))
        return OptimizeEngine.root_newton(npv_func, guess)

    # Lowercase aliases
    vlookup = VLOOKUP
    index_match = INDEX_MATCH
    countif = COUNTIF
    sumif = SUMIF
    pmt = PMT
    npv = NPV
    irr = IRR


# ==============================================================================
# 4. Stata Econometrics Engine (StataEngine)
# ==============================================================================

class StataEngine:
    """Replicates Stata statistical commands: summarize detail, robust OLS, logit, pwcorr."""

    @staticmethod
    def summarize(values: List[float], detail: bool = True) -> Dict[str, Any]:
        """Stata 'summarize var, detail' output metrics."""
        clean = sorted(_clean_finite_floats(values))
        n = len(clean)
        if n == 0:
            return {"obs": 0}
        mean = sum(clean) / n
        var = sum((x - mean) ** 2 for x in clean) / (n - 1) if n > 1 else 0.0
        sd = math.sqrt(var)

        # Percentiles via linear interpolation
        def pctl(p):
            idx = (n - 1) * p
            low = int(math.floor(idx))
            high = int(math.ceil(idx))
            if low == high:
                return clean[low]
            return clean[low] + (idx - low) * (clean[high] - clean[low])

        # Consistent N-denominator central moments (matches Stata summarize, detail & scipy.stats bias=True)
        m2 = sum((x - mean) ** 2 for x in clean) / n
        if m2 > 0.0 and n > 2:
            m3 = sum((x - mean) ** 3 for x in clean) / n
            skew = m3 / (m2 ** 1.5)
        else:
            skew = 0.0
        if m2 > 0.0 and n > 3:
            m4 = sum((x - mean) ** 4 for x in clean) / n
            kurt = m4 / (m2 * m2)
        else:
            kurt = 3.0

        res = {
            "obs": n,
            "mean": mean,
            "std_dev": sd,
            "variance": var,
            "skewness": skew,
            "kurtosis": kurt,
            "min": clean[0],
            "max": clean[-1]
        }
        if detail:
            res.update({
                "p1": pctl(0.01), "p5": pctl(0.05), "p10": pctl(0.10),
                "p25": pctl(0.25), "p50": pctl(0.50), "p75": pctl(0.75),
                "p90": pctl(0.90), "p95": pctl(0.95), "p99": pctl(0.99),
                "smallest": clean[:4], "largest": clean[-4:]
            })
            res["percentiles"] = {
                "1%": res.get("p1", 0.0),
                "5%": res.get("p5", 0.0),
                "10%": res.get("p10", 0.0),
                "25%": res.get("p25", 0.0),
                "50%": res.get("p50", 0.0),
                "75%": res.get("p75", 0.0),
                "90%": res.get("p90", 0.0),
                "95%": res.get("p95", 0.0),
                "99%": res.get("p99", 0.0),
            }
        return res

    @classmethod
    def summarize_detail(cls, values: List[float]) -> Dict[str, Any]:
        return cls.summarize(values, detail=True)

    @staticmethod
    def regress_robust(formula_or_y: str, dataset_or_x: Any = None, data_dict: Any = None) -> LinearRegressionResult:
        """
        Stata 'regress y x1 x2, robust' using White-Huber Heteroskedasticity-Consistent (HC1)
        Standard Errors: V_robust = (n / (n-k)) * (X^T X)^(-1) X^T diag(e_i^2) X (X^T X)^(-1).
        """
        if isinstance(dataset_or_x, list) and data_dict is not None:
            formula = f"{formula_or_y} ~ {' + '.join(dataset_or_x)}"
            dataset = data_dict
        else:
            formula = formula_or_y
            dataset = dataset_or_x

        if isinstance(dataset, dict):
            cols = list(dataset.keys())
            n_rows = len(dataset[cols[0]]) if cols else 0
            rows = [[dataset[c][r] for c in cols] for r in range(n_rows)]
            dataset = TabularDataset(name="data", columns=cols, rows=rows)
        model = RLibrary.lm(formula, dataset)
        parts = formula.split("~")
        y_col = parts[0].strip()
        x_terms = [t.strip() for t in parts[1].split("+") if t.strip()]

        valid_rows = []
        for r in dataset.rows:
            row_dict = {dataset.columns[i]: (r[i] if i < len(r) else None) for i in range(len(dataset.columns))}
            try:
                raw_y = row_dict[y_col]
                if raw_y is None or isinstance(raw_y, bool):
                    continue
                y_val = float(raw_y)
                if not math.isfinite(y_val):
                    continue
                x_vals = []
                valid_x = True
                for c in x_terms:
                    raw_x = row_dict[c]
                    if raw_x is None or isinstance(raw_x, bool):
                        valid_x = False
                        break
                    xv = float(raw_x)
                    if not math.isfinite(xv):
                        valid_x = False
                        break
                    x_vals.append(xv)
                if valid_x:
                    valid_rows.append((y_val, x_vals))
            except (ValueError, TypeError, KeyError):
                continue

        n = len(valid_rows)
        k = len(x_terms) + 1
        x_mat = [[1.0] + r[1] for r in valid_rows]
        xt = MatrixEngine.transpose(x_mat)
        xtx = MatrixEngine.matmul(xt, x_mat)
        xtx_inv = MatrixEngine.inverse(xtx)

        names = ["(Intercept)"] + x_terms
        betas = [model.coefficients[name] for name in names]

        # Residuals e_i
        e_sq = []
        for i in range(n):
            y_hat = sum(x_mat[i][j] * betas[j] for j in range(k))
            res = valid_rows[i][0] - y_hat
            e_sq.append(res * res)

        # X^T diag(e_i^2) X
        meat = MatrixEngine.zeros(k, k)
        for i in range(n):
            for r in range(k):
                x_ri = x_mat[i][r]
                for c in range(k):
                    meat[r][c] += x_ri * e_sq[i] * x_mat[i][c]

        # White-Huber HC1 sandwich covariance: n/(n-k) finite-sample adjustment matches Stata ", robust"
        hc0 = MatrixEngine.matmul(MatrixEngine.matmul(xtx_inv, meat), xtx_inv)
        df_adj = n / (n - k) if n > k else 1.0  # HC1 adjustment

        robust_se = {}
        robust_t = {}
        robust_p = {}
        for j, name in enumerate(names):
            se = math.sqrt(max(0.0, df_adj * hc0[j][j]))
            robust_se[name] = se
            if se <= 1e-15:
                if abs(betas[j]) > 1e-12:
                    t_val = math.copysign(float("inf"), betas[j])
                    pval = 0.0
                else:
                    t_val = 0.0
                    pval = 1.0
            else:
                t_val = betas[j] / se
                pval = 2.0 * (1.0 - StatDistributions.pt(abs(t_val), n - k))
            robust_t[name] = t_val
            robust_p[name] = min(1.0, max(0.0, pval))

        return LinearRegressionResult(
            formula=f"{formula} (Stata Robust HC1)",
            coefficients=model.coefficients,
            std_errors=robust_se,
            t_values=robust_t,
            p_values=robust_p,
            r_squared=model.r_squared,
            adj_r_squared=model.adj_r_squared,
            f_statistic=model.f_statistic,
            f_p_value=model.f_p_value,
            residual_std_error=model.residual_std_error,
            df_residuals=n - k,
            n_obs=n
        )


# ==============================================================================
# 5. Statistica Industrial & Multivariate Quality Control (StatisticaEngine)
# ==============================================================================

class StatisticaEngine:
    """
    Statistica industrial quality control, Shewhart charts, Six Sigma capability,
    and Principal Component Analysis (PCA).
    """

    @staticmethod
    def process_capability(values: List[float], usl: float, lsl: float) -> Dict[str, float]:
        """
        Calculates Six Sigma process capability indices Cp, Cpk, Pp, Ppk, and defect PPM.
        """
        usl_f, lsl_f = float(usl), float(lsl)
        if not (math.isfinite(usl_f) and math.isfinite(lsl_f)) or usl_f <= lsl_f:
            raise ValueError("USL and LSL must be finite with USL > LSL")
        clean = _clean_finite_floats(values)
        n = len(clean)
        if n < 3:
            raise ValueError("Need at least 3 finite points for capability analysis")
        mean = sum(clean) / n
        var = sum((x - mean) ** 2 for x in clean) / (n - 1)
        sigma = math.sqrt(var)

        tolerance = usl_f - lsl_f
        if sigma > 0.0:
            cp = tolerance / (6.0 * sigma)
            cpu = (usl_f - mean) / (3.0 * sigma)
            cpl = (mean - lsl_f) / (3.0 * sigma)
            cpk = min(cpu, cpl)
            p_above = 1.0 - StatDistributions.pnorm((usl_f - mean) / sigma)
            p_below = StatDistributions.pnorm((lsl_f - mean) / sigma)
            ppm = (p_above + p_below) * 1_000_000.0
        else:
            cp = float("inf")
            if lsl_f <= mean <= usl_f:
                cpu = float("inf")
                cpl = float("inf")
                cpk = float("inf")
                ppm = 0.0
            else:
                cpu = float("inf") if mean <= usl_f else float("-inf")
                cpl = float("inf") if mean >= lsl_f else float("-inf")
                cpk = float("-inf")
                ppm = 1_000_000.0

        return {
            "n": n,
            "mean": mean,
            "sigma": sigma,
            "USL": usl_f,
            "LSL": lsl_f,
            "Cp": cp,
            "Cpu": cpu,
            "Cpl": cpl,
            "Cpk": cpk,
            "cp": cp,
            "cpu": cpu,
            "cpl": cpl,
            "cpk": cpk,
            "PPM_defective": ppm
        }

    @staticmethod
    def xbar_r_chart(values: List[float], subgroup_size: int = 5) -> Dict[str, Any]:
        """
        Shewhart X-bar and R control chart calculation with UCL, CL, and LCL.
        """
        sg = _require_finite_int(subgroup_size, "subgroup_size")
        if sg < 2 or sg > 10:
            raise ValueError(f"subgroup_size must be an integer between 2 and 10, got {subgroup_size!r}")
        subgroup_size = sg
        clean = _clean_finite_floats(values)
        num_subgroups = len(clean) // subgroup_size
        if num_subgroups < 2:
            raise ValueError("Insufficient data points for subgrouped control chart")

        # Standard A2, D3, D4 constants for subgroup sizes 2..10
        a2_constants = {2: 1.880, 3: 1.023, 4: 0.729, 5: 0.577, 6: 0.483, 7: 0.419, 8: 0.373, 9: 0.337, 10: 0.308}
        d3_constants = {2: 0.0, 3: 0.0, 4: 0.0, 5: 0.0, 6: 0.0, 7: 0.076, 8: 0.136, 9: 0.184, 10: 0.223}
        d4_constants = {2: 3.267, 3: 2.574, 4: 2.282, 5: 2.114, 6: 2.004, 7: 1.924, 8: 1.864, 9: 1.816, 10: 1.777}

        a2 = a2_constants.get(subgroup_size, 0.577)
        d3 = d3_constants.get(subgroup_size, 0.0)
        d4 = d4_constants.get(subgroup_size, 2.114)

        x_bars = []
        ranges = []
        for i in range(num_subgroups):
            grp = clean[i * subgroup_size: (i + 1) * subgroup_size]
            x_bars.append(sum(grp) / subgroup_size)
            ranges.append(max(grp) - min(grp))

        x_double_bar = sum(x_bars) / num_subgroups
        r_bar = sum(ranges) / num_subgroups

        # Control limits
        xbar_ucl = x_double_bar + a2 * r_bar
        xbar_lcl = x_double_bar - a2 * r_bar
        r_ucl = d4 * r_bar
        r_lcl = d3 * r_bar

        # Check out-of-control points (Nelson Rule 1: beyond 3 sigma)
        ooc_xbar = [i for i, v in enumerate(x_bars) if v > xbar_ucl or v < xbar_lcl]
        ooc_r = [i for i, v in enumerate(ranges) if v > r_ucl or v < r_lcl]

        return {
            "num_subgroups": num_subgroups,
            "subgroup_size": subgroup_size,
            "x_double_bar": x_double_bar,
            "xbar_ucl": xbar_ucl,
            "xbar_lcl": xbar_lcl,
            "x_bars": x_bars,
            "r_bar": r_bar,
            "r_ucl": r_ucl,
            "r_lcl": r_lcl,
            "ranges": ranges,
            "out_of_control_xbar": ooc_xbar,
            "out_of_control_r": ooc_r
        }

    @staticmethod
    def shewhart_xbar_r(subgroups: List[List[float]]) -> Dict[str, Any]:
        """Convenience method accepting pre-grouped subgroups [[x1, x2, ...], ...]."""
        flat = [v for g in subgroups for v in g]
        size = len(subgroups[0]) if subgroups else 5
        res = StatisticaEngine.xbar_r_chart(flat, subgroup_size=size)
        res["xbar"] = res["x_bars"]
        res["cl_x"] = res["x_double_bar"]
        res["ucl_x"] = res["xbar_ucl"]
        res["lcl_x"] = res["xbar_lcl"]
        return res

    @staticmethod
    def pca(matrix: List[List[float]], var_names: Optional[List[str]] = None) -> Dict[str, Any]:
        """
        Principal Component Analysis (PCA) with correlation matrix, eigenvalues,
        variance explained, and factor loadings.
        """
        n = len(matrix)
        if n < 2 or not matrix[0]:
            raise ValueError("PCA requires at least 2 observations and 1 variable")
        p = len(matrix[0])
        var_names = var_names or [f"Var_{i+1}" for i in range(p)]

        # 1. Standardize matrix (Z-scores) so correlation-matrix PCA weights all feature scales equally;
        # zero-SD constant features divide by 1.0 to avoid NaN propagation
        means = [sum(matrix[r][c] for r in range(n)) / n for c in range(p)]
        sds = [math.sqrt(sum((matrix[r][c] - means[c]) ** 2 for r in range(n)) / (n - 1)) for c in range(p)]

        z = [[(matrix[r][c] - means[c]) / (sds[c] if sds[c] > 0 else 1.0) for c in range(p)] for r in range(n)]

        # 2. Correlation matrix R = (1 / (n-1)) Z^T Z
        zt = MatrixEngine.transpose(z)
        ztz = MatrixEngine.matmul(zt, z)
        corr = [[ztz[r][c] / (n - 1) for c in range(p)] for r in range(p)]

        # 3. Eigendecomposition of correlation matrix (using fixed app - aqq Jacobi solver)
        eigenvals, eigenvecs = MatrixEngine.eigenvalues_symmetric(corr)

        total_variance = sum(eigenvals) or 1.0
        var_explained = [val / total_variance for val in eigenvals]
        cum_variance = []
        cur = 0.0
        for v in var_explained:
            cur += v
            cum_variance.append(cur)

        # Loadings = eigenvector * sqrt(eigenvalue); clamp tiny negative numerical eigenvalues to 0.0
        loadings = []
        for r in range(p):
            row_load = [eigenvecs[r][c] * math.sqrt(max(0.0, eigenvals[c])) for c in range(p)]
            loadings.append(row_load)

        return {
            "n_obs": n,
            "n_components": p,
            "variables": var_names,
            "eigenvalues": eigenvals,
            "variance_explained": var_explained,
            "variance_explained_ratio": var_explained,
            "cumulative_variance": cum_variance,
            "loadings": loadings,
            "correlation_matrix": corr
        }


# ==============================================================================
# 6. Biostatistics, Survival Analysis, GLMs & ML Calibration Metrics
#    (Uses scipy when installed; exact pure-Python math fallbacks always work!)
# ==============================================================================

import random

try:
    from scipy import stats as _scipy_stats
    _SCIPY_AVAILABLE = True
except Exception:
    _scipy_stats = None
    _SCIPY_AVAILABLE = False


def _clean_finite_floats(seq: Any) -> List[float]:
    out: List[float] = []
    for v in seq:
        if v is None or isinstance(v, bool):
            continue
        try:
            fv = float(v)
            if math.isfinite(fv):
                out.append(fv)
        except (ValueError, TypeError):
            continue
    return out


def _midranks(values: List[float]) -> Tuple[List[float], List[int]]:
    """Computes 1-based midranks and tie-group sizes for a list of floats."""
    n = len(values)
    indexed = sorted(enumerate(values), key=lambda t: t[1])
    ranks = [0.0] * n
    tie_sizes: List[int] = []
    i = 0
    while i < n:
        j = i + 1
        while j < n and indexed[j][1] == indexed[i][1]:
            j += 1
        avg_rank = 0.5 * ((i + 1) + j)
        for k in range(i, j):
            ranks[indexed[k][0]] = avg_rank
        t_sz = j - i
        if t_sz > 1:
            tie_sizes.append(t_sz)
        i = j
    return ranks, tie_sizes


def _beta_ppf_pure(p: float, a: float, b: float, tol: float = 1e-12, max_iter: int = 120) -> float:
    """Pure-Python inverse regularized incomplete beta via monotone bisection."""
    if p <= 0.0:
        return 0.0
    if p >= 1.0:
        return 1.0
    lo, hi = 0.0, 1.0
    for _ in range(max_iter):
        mid = 0.5 * (lo + hi)
        cdf = StatDistributions._betainc(a, b, mid)
        if abs(cdf - p) < tol or (hi - lo) < tol:
            return mid
        if cdf < p:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def mann_whitney_u(
    x: List[float],
    y: List[float],
    alternative: str = "two-sided",
    use_scipy: bool = True,
) -> Dict[str, Any]:
    """
    Two-sample Mann-Whitney U (Wilcoxon rank-sum) test with tie correction,
    continuity correction, and rank-biserial correlation effect size.
    """
    xc = _clean_finite_floats(x)
    yc = _clean_finite_floats(y)
    n1, n2 = len(xc), len(yc)
    if n1 < 1 or n2 < 1:
        raise ValueError("Mann-Whitney U requires at least 1 finite observation per group.")

    combined = xc + yc
    ranks, tie_sizes = _midranks(combined)
    r1 = sum(ranks[:n1])
    u1 = r1 - n1 * (n1 + 1) / 2.0
    u2 = n1 * n2 - u1
    r_rb = (2.0 * u1) / (n1 * n2) - 1.0  # rank-biserial correlation in [-1, 1]

    # Normal approximation with exact tie variance adjustment
    n_tot = n1 + n2
    mu_u = n1 * n2 / 2.0
    tie_term = sum(t * t * t - t for t in tie_sizes)
    denom_tie = (n_tot * (n_tot - 1)) if n_tot > 1 else 1.0
    var_u = (n1 * n2 / 12.0) * max(0.0, (n_tot + 1.0) - tie_term / denom_tie)
    sd_u = math.sqrt(var_u)

    alt = alternative.lower()
    if sd_u <= 1e-15:
        z_stat = 0.0
        p_val = 1.0
    else:
        if alt == "greater":
            z_stat = (u1 - mu_u - 0.5) / sd_u
            p_val = max(0.0, min(1.0, 1.0 - StatDistributions.pnorm(z_stat)))
        elif alt == "less":
            z_stat = (u1 - mu_u + 0.5) / sd_u
            p_val = max(0.0, min(1.0, StatDistributions.pnorm(z_stat)))
        else:
            diff = abs(u1 - mu_u)
            z_abs = max(0.0, diff - 0.5) / sd_u
            z_stat = math.copysign(z_abs, u1 - mu_u)
            p_val = max(0.0, min(1.0, 2.0 * (1.0 - StatDistributions.pnorm(z_abs))))

    if use_scipy and _SCIPY_AVAILABLE and _scipy_stats is not None:
        try:
            sc_res = _scipy_stats.mannwhitneyu(xc, yc, alternative=alt)
            u1 = float(sc_res.statistic)
            u2 = n1 * n2 - u1
            p_val = float(sc_res.pvalue)
        except Exception as exc:
            log_suppressed(_logger, "scipy.stats.mannwhitneyu fallback to pure-Python", exc)

    return {
        "test": "Mann-Whitney U test",
        "u_statistic": float(u1),
        "u_min": float(min(u1, u2)),
        "u2_statistic": float(u2),
        "z_statistic": float(z_stat),
        "p_value": float(p_val),
        "rank_biserial_r": float(r_rb),
        "n_x": n1,
        "n_y": n2,
        "alternative": alt,
    }


def _wilcoxon_exact_cdf(w_int: int, n: int) -> float:
    """Exact null CDF P(W+ <= w_int) for untied Wilcoxon signed-rank with n non-zero diffs."""
    max_s = n * (n + 1) // 2
    if w_int < 0:
        return 0.0
    if w_int >= max_s:
        return 1.0
    # Subset-sum DP counts exact sign combinations achieving W+ <= w_int across all 2^n equally likely assignments
    dp = [0] * (max_s + 1)
    dp[0] = 1
    for k in range(1, n + 1):
        for s in range(max_s, k - 1, -1):
            dp[s] += dp[s - k]
    total = 1 << n
    return sum(dp[: w_int + 1]) / float(total)


def wilcoxon_signed_rank(
    x: List[float],
    y: Optional[List[float]] = None,
    alternative: str = "two-sided",
    use_scipy: bool = True,
) -> Dict[str, Any]:
    """
    Paired (or one-sample) Wilcoxon signed-rank test with exact small-sample DP
    and tie-corrected normal approximation fallback.
    """
    diffs: List[float] = []
    if y is None:
        diffs = _clean_finite_floats(x)
    else:
        if len(x) != len(y):
            raise ValueError("Wilcoxon signed-rank test requires equal-length paired samples.")
        for vx, vy in zip(x, y):
            if vx is None or vy is None or isinstance(vx, bool) or isinstance(vy, bool):
                continue
            try:
                fx, fy = float(vx), float(vy)
                if math.isfinite(fx) and math.isfinite(fy):
                    diffs.append(fx - fy)
            except (ValueError, TypeError):
                continue

    nz = [d for d in diffs if d != 0.0]
    n = len(nz)
    if n == 0:
        return {
            "test": "Wilcoxon signed-rank test",
            "w_statistic": 0.0,
            "w_plus": 0.0,
            "w_minus": 0.0,
            "z_statistic": 0.0,
            "p_value": 1.0,
            "n_nonzero": 0,
            "alternative": alternative.lower(),
        }

    abs_d = [abs(d) for d in nz]
    ranks, tie_sizes = _midranks(abs_d)
    w_plus = sum(r for d, r in zip(nz, ranks) if d > 0.0)
    w_minus = sum(r for d, r in zip(nz, ranks) if d < 0.0)
    w_stat = min(w_plus, w_minus)

    mean_w = n * (n + 1) / 4.0
    tie_corr = sum(t * t * t - t for t in tie_sizes) / 48.0
    var_w = max(0.0, n * (n + 1) * (2 * n + 1) / 24.0 - tie_corr)
    sd_w = math.sqrt(var_w)

    alt = alternative.lower()
    if sd_w <= 1e-15:
        z_stat = 0.0
    else:
        z_stat = (w_plus - mean_w) / sd_w

    # Exact distribution when n <= 20 and no ties; else tie-corrected normal approx
    if n <= 20 and not tie_sizes:
        wp_int = int(round(w_plus))
        wm_int = int(round(w_minus))
        if alt == "greater":
            p_val = _wilcoxon_exact_cdf(wm_int, n)
        elif alt == "less":
            p_val = _wilcoxon_exact_cdf(wp_int, n)
        else:
            p_val = min(1.0, 2.0 * _wilcoxon_exact_cdf(min(wp_int, wm_int), n))
    elif sd_w <= 1e-15:
        p_val = 1.0
    else:
        if alt == "greater":
            p_val = 1.0 - StatDistributions.pnorm((w_plus - mean_w - 0.5) / sd_w)
        elif alt == "less":
            p_val = StatDistributions.pnorm((w_plus - mean_w + 0.5) / sd_w)
        else:
            z_cc = max(0.0, abs(w_plus - mean_w) - 0.5) / sd_w
            p_val = 2.0 * (1.0 - StatDistributions.pnorm(z_cc))

    if use_scipy and _SCIPY_AVAILABLE and _scipy_stats is not None:
        try:
            sc_res = _scipy_stats.wilcoxon(nz, alternative=alt)
            p_val = float(sc_res.pvalue)
        except Exception as exc:
            log_suppressed(_logger, "scipy.stats.wilcoxon fallback to pure-Python", exc)

    return {
        "test": "Wilcoxon signed-rank test",
        "w_statistic": float(w_stat),
        "w_plus": float(w_plus),
        "w_minus": float(w_minus),
        "z_statistic": float(z_stat),
        "p_value": float(max(0.0, min(1.0, p_val))),
        "n_nonzero": n,
        "alternative": alt,
    }


def kruskal_wallis(*groups: Any) -> Dict[str, Any]:
    """Kruskal-Wallis H non-parametric rank-based one-way ANOVA with tie correction."""
    if len(groups) == 1 and isinstance(groups[0], (list, tuple)) and groups[0] and isinstance(groups[0][0], (list, tuple)):
        target_groups = groups[0]
    else:
        target_groups = groups

    clean_groups = [_clean_finite_floats(g) for g in target_groups]
    clean_groups = [g for g in clean_groups if g]
    k = len(clean_groups)
    if k < 2:
        raise ValueError("Kruskal-Wallis test requires at least 2 non-empty groups.")

    pooled: List[float] = []
    group_slices: List[Tuple[int, int]] = []
    for g in clean_groups:
        start = len(pooled)
        pooled.extend(g)
        group_slices.append((start, len(pooled)))

    n_tot = len(pooled)
    if n_tot <= k:
        raise ValueError("Kruskal-Wallis requires more total observations than groups.")

    ranks, tie_sizes = _midranks(pooled)
    sum_sq_r = 0.0
    for start, end in group_slices:
        n_i = end - start
        r_i = sum(ranks[start:end])
        sum_sq_r += (r_i * r_i) / float(n_i)

    h_raw = (12.0 / (n_tot * (n_tot + 1.0))) * sum_sq_r - 3.0 * (n_tot + 1.0)
    tie_denom = float(n_tot ** 3 - n_tot)
    tie_corr = 1.0 - (sum(t * t * t - t for t in tie_sizes) / tie_denom) if tie_denom > 0 else 1.0
    h_stat = max(0.0, h_raw / tie_corr) if tie_corr > 1e-15 else 0.0
    df = k - 1
    p_val = max(0.0, min(1.0, 1.0 - StatDistributions.pchisq(h_stat, df)))
    eps_sq = max(0.0, (h_stat - k + 1.0) / max(1.0, n_tot - k))

    return {
        "test": "Kruskal-Wallis H test",
        "h_statistic": float(h_stat),
        "df": df,
        "p_value": float(p_val),
        "epsilon_squared": float(eps_sq),
        "n_groups": k,
        "n_total": n_tot,
    }


def _require_finite_int(val: Any, name: str = "value") -> int:
    """Strictly validates finite integer arguments, blocking bool, NaN, and Inf OverflowError."""
    if isinstance(val, bool) or val is None:
        raise ValueError(f"{name} must be a finite integer, got {val!r}")
    if isinstance(val, int):
        return val
    try:
        fv = float(val)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{name} must be a finite integer, got {val!r}") from exc
    if not math.isfinite(fv):
        raise ValueError(f"{name} must be finite, got {val!r}")
    return int(fv)


def _parse_binary_indicator(val: Any) -> Optional[int]:
    """Parses strict binary 0/1 or bool indicator, returning None for NaN/Inf/None/invalid."""
    if val is None:
        return None
    if isinstance(val, bool):
        return 1 if val else 0
    if isinstance(val, int):
        return val if val in (0, 1) else None
    if isinstance(val, float):
        if not math.isfinite(val):
            return None
        if val == 0.0:
            return 0
        if val == 1.0:
            return 1
        return None
    s = str(val).strip().lower()
    if s in ("0", "0.0", "false"):
        return 0
    if s in ("1", "1.0", "true"):
        return 1
    return None


def fisher_exact_2x2(
    a: int,
    b: int,
    c: int,
    d: int,
    alternative: str = "two-sided",
) -> Dict[str, Any]:
    """Exact 2x2 Fisher's exact test via log-gamma hypergeometric PMF (zero overflow)."""
    ia = _require_finite_int(a, "a")
    ib = _require_finite_int(b, "b")
    ic = _require_finite_int(c, "c")
    id_ = _require_finite_int(d, "d")
    if min(ia, ib, ic, id_) < 0:
        raise ValueError("Contingency table counts must be non-negative integers.")

    r1 = ia + ib
    r2 = ic + id_
    c1 = ia + ic
    c2 = ib + id_
    n = r1 + r2
    if n == 0:
        return {
            "test": "Fisher's Exact Test (2x2)",
            "odds_ratio": float("nan"),
            "p_value": 1.0,
            "table": [[ia, ib], [ic, id_]],
            "n": 0,
            "alternative": alternative.lower(),
        }

    k_min = max(0, c1 - r2)
    k_max = min(r1, c1)
    if (k_max - k_min) > 1_000_000:
        raise ValueError(f"Fisher exact support size ({k_max - k_min + 1:,}) exceeds safe pure-Python cap.")

    log_const = (
        math.lgamma(r1 + 1)
        + math.lgamma(r2 + 1)
        + math.lgamma(c1 + 1)
        + math.lgamma(c2 + 1)
        - math.lgamma(n + 1)
    )

    def _hypergeom_prob(k: int) -> float:
        log_p = (
            log_const
            - math.lgamma(k + 1)
            - math.lgamma(r1 - k + 1)
            - math.lgamma(c1 - k + 1)
            - math.lgamma(r2 - c1 + k + 1)
        )
        return math.exp(log_p) if log_p > -745.0 else 0.0

    p_obs = _hypergeom_prob(ia)

    alt = alternative.lower()
    if alt == "less":
        p_val = sum(_hypergeom_prob(k) for k in range(k_min, ia + 1))
    elif alt == "greater":
        p_val = sum(_hypergeom_prob(k) for k in range(ia, k_max + 1))
    else:
        cutoff = p_obs * (1.0 + 1e-12)
        p_val = sum(p for p in (_hypergeom_prob(k) for k in range(k_min, k_max + 1)) if p <= cutoff)

    p_val = max(0.0, min(1.0, p_val))
    if ib * ic == 0:
        odds_ratio = float("inf") if ia * id_ > 0 else float("nan")
    else:
        odds_ratio = (ia * id_) / float(ib * ic)

    haldane_or = ((ia + 0.5) * (id_ + 0.5)) / ((ib + 0.5) * (ic + 0.5))
    return {
        "test": "Fisher's Exact Test (2x2)",
        "odds_ratio": float(odds_ratio),
        "haldane_odds_ratio": float(haldane_or),
        "p_value": float(p_val),
        "table": [[ia, ib], [ic, id_]],
        "n": n,
        "alternative": alt,
    }


def clopper_pearson_ci(k: int, n: int, alpha: float = 0.05) -> Dict[str, Any]:
    """Exact Clopper-Pearson binomial confidence interval for k successes in n trials."""
    ik = _require_finite_int(k, "k")
    in_ = _require_finite_int(n, "n")
    if in_ <= 0:
        raise ValueError("Total trials n must be a positive integer.")
    if ik < 0 or ik > in_:
        raise ValueError("Success count k must satisfy 0 <= k <= n.")
    if isinstance(alpha, bool) or not math.isfinite(float(alpha)) or not (0.0 < float(alpha) < 1.0):
        raise ValueError("alpha must be finite and in (0, 1).")
    alpha = float(alpha)

    lower = 0.0 if ik == 0 else _beta_ppf_pure(alpha / 2.0, float(ik), float(in_ - ik + 1))
    upper = 1.0 if ik == in_ else _beta_ppf_pure(1.0 - alpha / 2.0, float(ik + 1), float(in_ - ik))
    return {
        "k": ik,
        "n": in_,
        "proportion": ik / float(in_),
        "lower": float(lower),
        "upper": float(upper),
        "alpha": float(alpha),
        "confidence_level": float(1.0 - alpha),
    }


def adjust_pvalues(pvals: List[float], method: str = "bh") -> List[float]:
    """
    Multiple-testing p-value correction.
    Supports ``"bh"`` / ``"fdr_bh"`` / ``"fdr"`` (Benjamini-Hochberg),
    ``"bonferroni"``, and ``"holm"`` (Holm-Bonferroni).
    """
    m = len(pvals)
    if m == 0:
        return []

    raw = [float(p) for p in pvals]
    meth = (method or "bh").strip().lower()

    if meth in ("bonferroni", "bonf"):
        valid_cnt = sum(1 for p in raw if math.isfinite(p))
        return [min(1.0, max(0.0, p * valid_cnt)) if math.isfinite(p) else float("nan") for p in raw]

    valid_idx = [i for i, p in enumerate(raw) if math.isfinite(p)]
    mv = len(valid_idx)
    out = [float("nan")] * m
    if mv == 0:
        return out

    order = sorted(valid_idx, key=lambda idx: raw[idx])

    if meth in ("bh", "fdr", "fdr_bh", "benjamini-hochberg"):
        # Benjamini-Hochberg step-up: sweep from largest rank down to 1 taking a cumulative minimum
        # so adjusted q-values preserve monotone ordering with raw p-values
        adj_sorted = [0.0] * mv
        running_min = 1.0
        for rank_desc in range(mv, 0, -1):
            orig_i = order[rank_desc - 1]
            val = raw[orig_i] * mv / float(rank_desc)
            running_min = min(running_min, val)
            adj_sorted[rank_desc - 1] = min(1.0, max(0.0, running_min))
        for pos, orig_i in enumerate(order):
            out[orig_i] = adj_sorted[pos]
        return out

    if meth in ("holm", "holm-bonferroni"):
        # Holm step-down: sweep ascending taking a cumulative maximum to enforce monotonic adjusted p-values
        running_max = 0.0
        for pos, orig_i in enumerate(order):
            val = raw[orig_i] * (mv - pos)
            running_max = max(running_max, val)
            out[orig_i] = min(1.0, max(0.0, running_max))
        return out

    raise ValueError(f"Unsupported p-value adjustment method: {method!r}")


def _prepare_design_matrix(
    X: Any,
    add_intercept: bool = True,
    feature_names: Optional[List[str]] = None,
) -> Tuple[List[List[float]], List[str]]:
    if not X:
        raise ValueError("Feature matrix X cannot be empty.")
    if not isinstance(X[0], (list, tuple)):
        rows = [[float(v)] for v in X]
    else:
        rows = [[float(v) for v in r] for r in X]
    p = len(rows[0])
    names = list(feature_names) if feature_names and len(feature_names) == p else [f"x{j + 1}" for j in range(p)]
    if add_intercept:
        design = [[1.0] + r for r in rows]
        names = ["(Intercept)"] + names
    else:
        design = rows
    return design, names


def _safe_invert_symmetric(mat: List[List[float]]) -> List[List[float]]:
    """Inverts symmetric matrix with tiny Levenberg-Marquardt ridge fallback if near-singular."""
    try:
        return MatrixEngine.inverse(mat)
    except Exception:
        k = len(mat)
        for eps in (1e-9, 1e-7, 1e-5, 1e-3):
            reg = [[mat[r][c] + (eps if r == c else 0.0) for c in range(k)] for r in range(k)]
            try:
                return MatrixEngine.inverse(reg)
            except Exception:
                continue
        raise ValueError("Design information matrix is singular even after regularization.")


def logistic_regression_irls(
    X: Any,
    y: List[float],
    max_iter: int = 50,
    tol: float = 1e-8,
    add_intercept: bool = True,
    feature_names: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    Pure-Python Iteratively Reweighted Least Squares (IRLS / Newton-Raphson) binary
    logistic regression returning coefficients, SEs, Wald z-stats, p-values, odds ratios,
    and 95% confidence intervals.
    """
    x_mat, names = _prepare_design_matrix(X, add_intercept=add_intercept, feature_names=feature_names)
    y_vec = [float(v) for v in y]
    n = len(y_vec)
    k = len(names)
    if len(x_mat) != n or n <= k:
        raise ValueError(f"Logistic regression requires len(X)==len(y) and n > k (got n={n}, k={k}).")
    if any(v not in (0.0, 1.0) for v in y_vec):
        raise ValueError("Binary logistic regression requires y values in {0, 1}.")

    beta = [0.0] * k
    converged = False
    iters = 0
    cov = [[0.0] * k for _ in range(k)]

    for it in range(1, max_iter + 1):
        iters = it
        xtwx = [[0.0] * k for _ in range(k)]
        grad = [0.0] * k
        for i in range(n):
            eta = sum(x_mat[i][j] * beta[j] for j in range(k))
            # Clamp linear predictor eta to [-30, 30] against exp() overflow and floor Fisher weight
            # w_i = p_i(1-p_i) at 1e-12 so quasi-complete separation does not collapse the Hessian
            eta_c = max(-30.0, min(30.0, eta))
            p_i = 1.0 / (1.0 + math.exp(-eta_c))
            w_i = max(1e-12, p_i * (1.0 - p_i))
            resid = y_vec[i] - p_i
            row = x_mat[i]
            # Accumulate only the upper triangle of symmetric Fisher information X^T W X, then mirror
            for r in range(k):
                grad[r] += row[r] * resid
                xr_w = row[r] * w_i
                for c in range(r, k):
                    xtwx[r][c] += xr_w * row[c]
        for r in range(k):
            for c in range(r):
                xtwx[r][c] = xtwx[c][r]

        cov = _safe_invert_symmetric(xtwx)
        delta = MatrixEngine.mat_vec_mul(cov, grad)
        # Step damping caps large Newton updates under near-separation to prevent divergence
        max_step = max(abs(d) for d in delta) if delta else 0.0
        scale = min(1.0, 5.0 / max_step) if max_step > 5.0 else 1.0
        for j in range(k):
            beta[j] += scale * delta[j]
        if max_step < tol:
            converged = True
            break

    # Final log-likelihood and covariance
    ll = 0.0
    xtwx = [[0.0] * k for _ in range(k)]
    for i in range(n):
        eta = max(-30.0, min(30.0, sum(x_mat[i][j] * beta[j] for j in range(k))))
        p_i = 1.0 / (1.0 + math.exp(-eta))
        p_clip = max(1e-15, min(1.0 - 1e-15, p_i))
        ll += y_vec[i] * math.log(p_clip) + (1.0 - y_vec[i]) * math.log(1.0 - p_clip)
        w_i = max(1e-12, p_i * (1.0 - p_i))
        row = x_mat[i]
        for r in range(k):
            xr_w = row[r] * w_i
            for c in range(r, k):
                xtwx[r][c] += xr_w * row[c]
    for r in range(k):
        for c in range(r):
            xtwx[r][c] = xtwx[c][r]
    cov = _safe_invert_symmetric(xtwx)

    z_crit = StatDistributions.qnorm(0.975)
    coefs: Dict[str, float] = {}
    ses: Dict[str, float] = {}
    z_stats: Dict[str, float] = {}
    p_vals: Dict[str, float] = {}
    odds_ratios: Dict[str, float] = {}
    ci_95: Dict[str, Tuple[float, float]] = {}

    for j, name in enumerate(names):
        b_j = beta[j]
        se_j = math.sqrt(max(0.0, cov[j][j]))
        z_j = (b_j / se_j) if se_j > 1e-15 else 0.0
        p_j = max(0.0, min(1.0, 2.0 * (1.0 - StatDistributions.pnorm(abs(z_j)))))
        lo_log = max(-50.0, min(50.0, b_j - z_crit * se_j))
        hi_log = max(-50.0, min(50.0, b_j + z_crit * se_j))
        coefs[name] = b_j
        ses[name] = se_j
        z_stats[name] = z_j
        p_vals[name] = p_j
        odds_ratios[name] = math.exp(max(-50.0, min(50.0, b_j)))
        ci_95[name] = (math.exp(lo_log), math.exp(hi_log))

    y_bar = max(1e-15, min(1.0 - 1e-15, sum(y_vec) / n))
    ll_null = sum(yi * math.log(y_bar) + (1.0 - yi) * math.log(1.0 - y_bar) for yi in y_vec)
    pseudo_r2 = 1.0 - (ll / ll_null) if ll_null < 0 else 0.0

    return {
        "model": "Logistic Regression (IRLS)",
        "feature_names": names,
        "coefficients": coefs,
        "std_errors": ses,
        "z_stats": z_stats,
        "p_values": p_vals,
        "odds_ratios": odds_ratios,
        "ci_95": ci_95,
        "log_likelihood": float(ll),
        "aic": float(2.0 * k - 2.0 * ll),
        "pseudo_r2": float(pseudo_r2),
        "converged": converged,
        "iterations": iters,
        "n_obs": n,
    }


def poisson_regression_irls(
    X: Any,
    y: List[float],
    max_iter: int = 50,
    tol: float = 1e-8,
    add_intercept: bool = True,
    feature_names: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    Pure-Python IRLS Poisson log-linear regression for count outcomes (y >= 0),
    returning coefficients, SEs, z-stats, p-values, incidence rate ratios (IRR),
    and 95% confidence intervals.
    """
    x_mat, names = _prepare_design_matrix(X, add_intercept=add_intercept, feature_names=feature_names)
    y_vec = [float(v) for v in y]
    n = len(y_vec)
    k = len(names)
    if len(x_mat) != n or n <= k:
        raise ValueError(f"Poisson regression requires len(X)==len(y) and n > k (got n={n}, k={k}).")
    if any(v < 0.0 or not math.isfinite(v) for v in y_vec):
        raise ValueError("Poisson regression requires finite non-negative count values y >= 0.")

    beta = [0.0] * k
    # Warm-start intercept at log(mean(y)) so initial IRLS weights mu_i match count scale immediately
    if add_intercept:
        y_mean = sum(y_vec) / n
        beta[0] = math.log(max(0.1, y_mean))

    converged = False
    iters = 0
    cov = [[0.0] * k for _ in range(k)]

    for it in range(1, max_iter + 1):
        iters = it
        xtwx = [[0.0] * k for _ in range(k)]
        grad = [0.0] * k
        for i in range(n):
            # Clamp log-link eta to [-20, 20] so exp(eta) stays bounded and Fisher weights never overflow
            eta = max(-20.0, min(20.0, sum(x_mat[i][j] * beta[j] for j in range(k))))
            mu_i = math.exp(eta)
            w_i = max(1e-12, mu_i)
            resid = y_vec[i] - mu_i
            row = x_mat[i]
            for r in range(k):
                grad[r] += row[r] * resid
                xr_w = row[r] * w_i
                for c in range(r, k):
                    xtwx[r][c] += xr_w * row[c]
        for r in range(k):
            for c in range(r):
                xtwx[r][c] = xtwx[c][r]

        cov = _safe_invert_symmetric(xtwx)
        delta = MatrixEngine.mat_vec_mul(cov, grad)
        # Tighter step damping (2.5) prevents exponential overshoot under the canonical log link
        max_step = max(abs(d) for d in delta) if delta else 0.0
        scale = min(1.0, 2.5 / max_step) if max_step > 2.5 else 1.0
        for j in range(k):
            beta[j] += scale * delta[j]
        if max_step < tol:
            converged = True
            break

    ll = 0.0
    deviance = 0.0
    xtwx = [[0.0] * k for _ in range(k)]
    for i in range(n):
        eta = max(-20.0, min(20.0, sum(x_mat[i][j] * beta[j] for j in range(k))))
        mu_i = max(1e-12, math.exp(eta))
        yi = y_vec[i]
        ll += yi * math.log(mu_i) - mu_i - math.lgamma(yi + 1.0)
        if yi > 0.0:
            deviance += 2.0 * (yi * math.log(yi / mu_i) - (yi - mu_i))
        else:
            deviance += 2.0 * mu_i
        row = x_mat[i]
        for r in range(k):
            xr_w = row[r] * mu_i
            for c in range(r, k):
                xtwx[r][c] += xr_w * row[c]
    for r in range(k):
        for c in range(r):
            xtwx[r][c] = xtwx[c][r]
    cov = _safe_invert_symmetric(xtwx)

    z_crit = StatDistributions.qnorm(0.975)
    coefs: Dict[str, float] = {}
    ses: Dict[str, float] = {}
    z_stats: Dict[str, float] = {}
    p_vals: Dict[str, float] = {}
    rate_ratios: Dict[str, float] = {}
    ci_95: Dict[str, Tuple[float, float]] = {}

    for j, name in enumerate(names):
        b_j = beta[j]
        se_j = math.sqrt(max(0.0, cov[j][j]))
        z_j = (b_j / se_j) if se_j > 1e-15 else 0.0
        p_j = max(0.0, min(1.0, 2.0 * (1.0 - StatDistributions.pnorm(abs(z_j)))))
        lo_log = max(-50.0, min(50.0, b_j - z_crit * se_j))
        hi_log = max(-50.0, min(50.0, b_j + z_crit * se_j))
        coefs[name] = b_j
        ses[name] = se_j
        z_stats[name] = z_j
        p_vals[name] = p_j
        rate_ratios[name] = math.exp(max(-50.0, min(50.0, b_j)))
        ci_95[name] = (math.exp(lo_log), math.exp(hi_log))

    return {
        "model": "Poisson Regression (IRLS)",
        "feature_names": names,
        "coefficients": coefs,
        "std_errors": ses,
        "z_stats": z_stats,
        "p_values": p_vals,
        "rate_ratios": rate_ratios,
        "ci_95": ci_95,
        "log_likelihood": float(ll),
        "deviance": float(deviance),
        "aic": float(2.0 * k - 2.0 * ll),
        "converged": converged,
        "iterations": iters,
        "n_obs": n,
    }


def kaplan_meier(
    times: List[float],
    events: List[int],
    alpha: float = 0.05,
) -> Dict[str, Any]:
    """
    Product-limit Kaplan-Meier survival curve estimator with Greenwood standard error,
    95% confidence intervals, censoring counts, and median survival time.
    """
    if len(times) != len(events) or not times:
        raise ValueError("kaplan_meier requires non-empty equal-length times and events sequences.")

    records: List[Tuple[float, int]] = []
    for t, e in zip(times, events):
        if t is None or isinstance(t, bool):
            continue
        try:
            ft = float(t)
        except (TypeError, ValueError):
            continue
        ie = _parse_binary_indicator(e)
        if math.isfinite(ft) and ft >= 0.0 and ie is not None:
            records.append((ft, ie))
    if not records:
        raise ValueError("No valid non-negative finite survival times with binary (0/1) events provided.")

    records.sort(key=lambda r: r[0])
    n_total = len(records)
    z_crit = StatDistributions.qnorm(1.0 - alpha / 2.0)

    distinct_times = sorted(set(r[0] for r in records))
    km_times: List[float] = [0.0]
    survival: List[float] = [1.0]
    ci_lower: List[float] = [1.0]
    ci_upper: List[float] = [1.0]
    n_at_risk_list: List[int] = [n_total]
    n_events_list: List[int] = [0]
    n_censored_list: List[int] = [0]

    s_curr = 1.0
    greenwood_sum = 0.0
    n_risk = n_total
    median_surv: Optional[float] = None
    idx = 0

    for t in distinct_times:
        d_i = 0
        c_i = 0
        while idx < n_total and records[idx][0] == t:
            if records[idx][1] == 1:
                d_i += 1
            else:
                c_i += 1
            idx += 1

        # Standard KM convention: update S(t) and Greenwood variance term BEFORE removing subjects
        # censored at t (subjects censored at t are still at risk for events occurring at time t)
        if n_risk > 0 and d_i > 0:
            s_curr *= 1.0 - (d_i / float(n_risk))
            if n_risk > d_i:
                greenwood_sum += d_i / float(n_risk * (n_risk - d_i))

        se = s_curr * math.sqrt(max(0.0, greenwood_sum))
        lo = max(0.0, min(1.0, s_curr - z_crit * se))
        hi = max(0.0, min(1.0, s_curr + z_crit * se))

        km_times.append(t)
        survival.append(s_curr)
        ci_lower.append(lo)
        ci_upper.append(hi)
        n_at_risk_list.append(n_risk)
        n_events_list.append(d_i)
        n_censored_list.append(c_i)

        if median_surv is None and s_curr <= 0.5:
            median_surv = t

        n_risk -= (d_i + c_i)

    return {
        "times": km_times,
        "survival": survival,
        "ci_lower": ci_lower,
        "ci_upper": ci_upper,
        "n_at_risk": n_at_risk_list,
        "n_events": n_events_list,
        "n_censored": n_censored_list,
        "median_survival": median_surv,
        "n_total": n_total,
    }


def log_rank_test(
    t1: List[float],
    e1: List[int],
    t2: List[float],
    e2: List[int],
) -> Dict[str, Any]:
    """Mantel-Haenszel log-rank test comparing two Kaplan-Meier survival curves."""
    if len(t1) != len(e1) or len(t2) != len(e2) or not t1 or not t2:
        raise ValueError("log_rank_test requires non-empty paired (times, events) for both groups.")

    g1: List[Tuple[float, int]] = []
    for t, e in zip(t1, e1):
        if t is None or isinstance(t, bool):
            continue
        try:
            ft = float(t)
        except (TypeError, ValueError):
            continue
        ie = _parse_binary_indicator(e)
        if math.isfinite(ft) and ft >= 0.0 and ie is not None:
            g1.append((ft, ie))

    g2: List[Tuple[float, int]] = []
    for t, e in zip(t2, e2):
        if t is None or isinstance(t, bool):
            continue
        try:
            ft = float(t)
        except (TypeError, ValueError):
            continue
        ie = _parse_binary_indicator(e)
        if math.isfinite(ft) and ft >= 0.0 and ie is not None:
            g2.append((ft, ie))

    if not g1 or not g2:
        raise ValueError("Both groups require at least 1 valid finite non-negative survival time and binary event.")

    event_times = sorted(set(t for t, e in g1 if e == 1) | set(t for t, e in g2 if e == 1))
    obs1 = 0.0
    exp1 = 0.0
    obs2 = 0.0
    exp2 = 0.0
    var_sum = 0.0

    for t in event_times:
        n1 = sum(1 for ti, _ in g1 if ti >= t)
        n2 = sum(1 for ti, _ in g2 if ti >= t)
        d1 = sum(1 for ti, ei in g1 if ti == t and ei == 1)
        d2 = sum(1 for ti, ei in g2 if ti == t and ei == 1)
        n = n1 + n2
        d = d1 + d2
        if n <= 0 or d <= 0:
            continue
        e1_t = n1 * (d / float(n))
        e2_t = n2 * (d / float(n))
        obs1 += d1
        exp1 += e1_t
        obs2 += d2
        exp2 += e2_t
        if n > 1:
            var_sum += (n1 * n2 * d * (n - d)) / float(n * n * (n - 1))

    if var_sum <= 1e-15:
        chi2 = 0.0
        p_val = 1.0
    else:
        chi2 = ((obs1 - exp1) ** 2) / var_sum
        p_val = max(0.0, min(1.0, 1.0 - StatDistributions.pchisq(chi2, 1.0)))

    return {
        "test": "Log-Rank Test (Mantel-Haenszel)",
        "chi2_statistic": float(chi2),
        "df": 1,
        "p_value": float(p_val),
        "observed_1": float(obs1),
        "expected_1": float(exp1),
        "observed_2": float(obs2),
        "expected_2": float(exp2),
        "variance": float(var_sum),
    }


def shapiro_wilk_approx(x: List[float], use_scipy: bool = True) -> Dict[str, Any]:
    """
    Shapiro-Wilk normality test (uses ``scipy.stats.shapiro`` when available,
    with pure-Python Blom normal-order correlation + Royston (1992) transformation fallback).
    """
    xc = sorted(_clean_finite_floats(x))
    n = len(xc)
    if n < 3:
        raise ValueError("Shapiro-Wilk test requires at least 3 finite observations.")

    mean_x = sum(xc) / n
    ss = sum((v - mean_x) ** 2 for v in xc)
    if ss <= 1e-24:
        return {"test": "Shapiro-Wilk normality test", "w_statistic": 1.0, "p_value": 1.0, "n": n, "is_normal_05": True}

    if use_scipy and _SCIPY_AVAILABLE and _scipy_stats is not None:
        try:
            sc_w, sc_p = _scipy_stats.shapiro(xc)
            return {
                "test": "Shapiro-Wilk normality test",
                "w_statistic": float(sc_w),
                "p_value": float(sc_p),
                "n": n,
                "is_normal_05": bool(sc_p >= 0.05),
            }
        except Exception as exc:
            log_suppressed(_logger, "scipy.stats.shapiro fallback to pure-Python", exc)

    # Pure-Python Blom normal order scores + Royston (1992) log-W normal approximation
    m = [StatDistributions.qnorm((i + 1 - 0.375) / (n + 0.25)) for i in range(n)]
    m_norm = math.sqrt(sum(v * v for v in m)) or 1.0
    a = [v / m_norm for v in m]
    num = sum(a[i] * xc[i] for i in range(n))
    w_stat = min(1.0, max(0.0, (num * num) / ss))

    if w_stat >= 1.0 - 1e-12:
        p_val = 1.0
    else:
        ln_n = math.log(n)
        if n <= 11:
            gamma = 0.459 * n - 2.273
            y = -math.log(max(1e-15, gamma - math.log(max(1e-15, 1.0 - w_stat)))) if (gamma - math.log(max(1e-15, 1.0 - w_stat))) > 0 else 0.0
            mu = -0.0006714 * (n ** 3) + 0.025054 * (n ** 2) - 0.39978 * n + 0.5440
            sigma = math.exp(-0.0020322 * (n ** 3) + 0.062767 * (n ** 2) - 0.77857 * n + 1.3822)
        else:
            y = math.log(max(1e-15, 1.0 - w_stat))
            mu = 0.0038915 * (ln_n ** 3) - 0.083751 * (ln_n ** 2) - 0.31082 * ln_n - 1.5861
            sigma = math.exp(0.0030302 * (ln_n ** 2) - 0.082676 * ln_n - 0.4803)
        z = (y - mu) / max(1e-12, sigma)
        p_val = max(0.0, min(1.0, 1.0 - StatDistributions.pnorm(z)))

    return {
        "test": "Shapiro-Wilk normality test",
        "w_statistic": float(w_stat),
        "p_value": float(p_val),
        "n": n,
        "is_normal_05": bool(p_val >= 0.05),
    }


def levene_test(*groups: Any, center: str = "median") -> Dict[str, Any]:
    """
    Levene / Brown-Forsythe test for homogeneity of variances across 2+ groups.
    Defaults to ``center="median"`` (Brown-Forsythe robust variant).
    """
    if len(groups) == 1 and isinstance(groups[0], (list, tuple)) and groups[0] and isinstance(groups[0][0], (list, tuple)):
        target_groups = groups[0]
    else:
        target_groups = groups

    clean_groups = [_clean_finite_floats(g) for g in target_groups]
    clean_groups = [g for g in clean_groups if g]
    if len(clean_groups) < 2:
        raise ValueError("Levene's test requires at least 2 non-empty groups.")

    c_mode = (center or "median").strip().lower()
    z_groups: List[List[float]] = []
    for g in clean_groups:
        if c_mode == "mean":
            ctr = sum(g) / len(g)
        else:
            sg = sorted(g)
            m = len(sg)
            ctr = sg[m // 2] if m % 2 == 1 else 0.5 * (sg[m // 2 - 1] + sg[m // 2])
        z_groups.append([abs(v - ctr) for v in g])

    anova = RLibrary.anova_oneway(*z_groups)
    return {
        "test": f"Levene's Test (center={c_mode})",
        "f_statistic": float(anova["f_statistic"]),
        "p_value": float(anova["p_value"]),
        "df_between": int(anova["df_between"]),
        "df_within": int(anova["df_within"]),
        "center": c_mode,
    }


def compute_vif(X: Any, feature_names: Optional[List[str]] = None) -> Dict[str, float]:
    """
    Computes Variance Inflation Factor (VIF) for every predictor column in X.
    VIF_j = 1 / (1 - R_j^2) where R_j^2 comes from regressing X_j on all other predictors.
    """
    if not X or not isinstance(X[0], (list, tuple)):
        raise ValueError("compute_vif requires a 2D matrix X with at least 2 columns.")
    rows = [[float(v) for v in r] for r in X]
    n = len(rows)
    p = len(rows[0])
    if p < 2 or n <= p:
        raise ValueError(f"compute_vif requires at least 2 predictors and n > p (got n={n}, p={p}).")

    names = list(feature_names) if feature_names and len(feature_names) == p else [f"x{j + 1}" for j in range(p)]
    vifs: Dict[str, float] = {}

    for j in range(p):
        y_j = [rows[i][j] for i in range(n)]
        other_cols = [c for c in range(p) if c != j]
        x_other = [[1.0] + [rows[i][c] for c in other_cols] for i in range(n)]
        y_mean = sum(y_j) / n
        tss = sum((v - y_mean) ** 2 for v in y_j)
        if tss <= 1e-24:
            vifs[names[j]] = float("inf")
            continue
        xt = MatrixEngine.transpose(x_other)
        xtx = MatrixEngine.matmul(xt, x_other)
        try:
            xtx_inv = MatrixEngine.inverse(xtx)
            beta = MatrixEngine.mat_vec_mul(xtx_inv, MatrixEngine.mat_vec_mul(xt, y_j))
            rss = sum(
                (y_j[i] - sum(x_other[i][m] * beta[m] for m in range(len(beta)))) ** 2
                for i in range(n)
            )
            r2 = max(0.0, min(1.0, 1.0 - rss / tss))
            vifs[names[j]] = float("inf") if r2 >= 1.0 - 1e-12 else float(1.0 / (1.0 - r2))
        except Exception:
            vifs[names[j]] = float("inf")

    return vifs


def bootstrap_ci(
    values: List[float],
    stat_fn: Callable[[List[float]], float],
    n_boot: int = 500,
    alpha: float = 0.05,
    seed: int = 42,
) -> Dict[str, Any]:
    """Deterministic seeded non-parametric percentile bootstrap confidence interval."""
    clean = _clean_finite_floats(values)
    n = len(clean)
    if n < 2:
        raise ValueError("bootstrap_ci requires at least 2 finite observations.")
    nb_int = _require_finite_int(n_boot, "n_boot")
    if nb_int < 10 or nb_int > 200_000:
        raise ValueError(f"n_boot must be between 10 and 200,000, got {n_boot!r}")
    if isinstance(alpha, bool) or not math.isfinite(float(alpha)) or not (0.0 < float(alpha) < 1.0):
        raise ValueError(f"alpha must be finite and in (0, 1), got {alpha!r}")
    alpha = float(alpha)

    # Use an isolated Random(seed) instance so bootstrap resampling never mutates global random state
    rng = random.Random(seed)
    estimate = float(stat_fn(clean))
    replicates: List[float] = []
    for _ in range(nb_int):
        sample = [clean[rng.randrange(n)] for _ in range(n)]
        val = float(stat_fn(sample))
        if math.isfinite(val):
            replicates.append(val)

    if not replicates:
        raise ValueError("Bootstrap statistic produced no finite replicates.")

    replicates.sort()
    m = len(replicates)

    def _pctl(q: float) -> float:
        pos = (m - 1) * q
        lo = int(math.floor(pos))
        hi = int(math.ceil(pos))
        if lo == hi:
            return replicates[lo]
        return replicates[lo] + (pos - lo) * (replicates[hi] - replicates[lo])

    mean_rep = sum(replicates) / m
    se = math.sqrt(sum((r - mean_rep) ** 2 for r in replicates) / max(1, m - 1))

    return {
        "estimate": estimate,
        "lower": float(_pctl(alpha / 2.0)),
        "upper": float(_pctl(1.0 - alpha / 2.0)),
        "std_error": float(se),
        "n_boot": m,
        "alpha": float(alpha),
        "seed": seed,
    }


def roc_pr_calibration_metrics(
    y_true: List[int],
    y_prob: List[float],
    threshold: float = 0.5,
    n_bins: int = 10,
) -> Dict[str, Any]:
    """
    Computes binary classification discrimination & calibration metrics:
    ROC curve & ROC-AUC, Precision-Recall curve & PR-AUC (Average Precision),
    Brier score, Expected Calibration Error (ECE), and confusion matrix at ``threshold``.
    """
    if len(y_true) != len(y_prob) or not y_true:
        raise ValueError("roc_pr_calibration_metrics requires equal-length non-empty y_true and y_prob.")

    nb = _require_finite_int(n_bins, "n_bins")
    nb = max(2, min(1000, nb))
    if isinstance(threshold, bool) or not math.isfinite(float(threshold)):
        raise ValueError(f"threshold must be finite, got {threshold!r}")
    threshold = float(threshold)

    pairs: List[Tuple[int, float]] = []
    for yt, yp in zip(y_true, y_prob):
        iy = _parse_binary_indicator(yt)
        if iy is None or yp is None or isinstance(yp, bool):
            continue
        try:
            fp = float(yp)
        except (TypeError, ValueError):
            continue
        if math.isfinite(fp):
            pairs.append((iy, max(0.0, min(1.0, fp))))
    n = len(pairs)
    n_pos = sum(y for y, _ in pairs)
    n_neg = n - n_pos
    if n == 0 or n_pos == 0 or n_neg == 0:
        raise ValueError("roc_pr_calibration_metrics requires both positive (1) and negative (0) examples.")

    # Sort descending by predicted probability
    pairs_desc = sorted(pairs, key=lambda t: t[1], reverse=True)

    # Exact ROC and PR curves handling tied probabilities as simultaneous threshold steps
    fpr_list: List[float] = [0.0]
    tpr_list: List[float] = [0.0]
    roc_thresholds: List[float] = [float("inf")]

    recall_list: List[float] = [0.0]
    precision_list: List[float] = [1.0]
    pr_thresholds: List[float] = []

    # Process all tied probabilities together before emitting curve points so ROC/PR coordinates
    # remain invariant to input ordering of tied scores
    tp_cum = 0
    fp_cum = 0
    idx = 0
    while idx < n:
        prob_val = pairs_desc[idx][1]
        while idx < n and pairs_desc[idx][1] == prob_val:
            if pairs_desc[idx][0] == 1:
                tp_cum += 1
            else:
                fp_cum += 1
            idx += 1
        tpr = tp_cum / float(n_pos)
        fpr = fp_cum / float(n_neg)
        prec = tp_cum / float(tp_cum + fp_cum) if (tp_cum + fp_cum) > 0 else 1.0
        fpr_list.append(fpr)
        tpr_list.append(tpr)
        roc_thresholds.append(prob_val)
        recall_list.append(tpr)
        precision_list.append(prec)
        pr_thresholds.append(prob_val)

    # Trapezoidal ROC-AUC
    roc_auc = 0.0
    for i in range(1, len(fpr_list)):
        roc_auc += (fpr_list[i] - fpr_list[i - 1]) * 0.5 * (tpr_list[i] + tpr_list[i - 1])

    # Average Precision (stepwise PR-AUC, matches scikit-learn average_precision_score)
    pr_auc = 0.0
    for i in range(1, len(recall_list)):
        pr_auc += (recall_list[i] - recall_list[i - 1]) * precision_list[i]

    # Brier score
    brier = sum((p - y) ** 2 for y, p in pairs) / float(n)

    # Expected Calibration Error (ECE) over n_bins uniform bins in [0, 1];
    # the final bin is closed on the right [lo, 1.0] so exact probability 1.0 is never dropped
    ece = 0.0
    cal_bins: List[Dict[str, Any]] = []
    for b in range(nb):
        lo = b / float(nb)
        hi = (b + 1) / float(nb)
        in_bin = [
            (y, p) for y, p in pairs
            if (lo <= p <= hi if b == nb - 1 else lo <= p < hi)
        ]
        if not in_bin:
            continue
        acc_b = sum(y for y, _ in in_bin) / float(len(in_bin))
        conf_b = sum(p for _, p in in_bin) / float(len(in_bin))
        ece += (len(in_bin) / float(n)) * abs(acc_b - conf_b)
        cal_bins.append(
            {
                "bin_lower": lo,
                "bin_upper": hi,
                "count": len(in_bin),
                "accuracy": acc_b,
                "confidence": conf_b,
            }
        )

    # Confusion matrix at threshold
    tp = sum(1 for y, p in pairs if y == 1 and p >= threshold)
    fp = sum(1 for y, p in pairs if y == 0 and p >= threshold)
    tn = sum(1 for y, p in pairs if y == 0 and p < threshold)
    fn = sum(1 for y, p in pairs if y == 1 and p < threshold)

    accuracy = (tp + tn) / float(n)
    prec_t = tp / float(tp + fp) if (tp + fp) > 0 else 0.0
    rec_t = tp / float(tp + fn) if (tp + fn) > 0 else 0.0
    spec_t = tn / float(tn + fp) if (tn + fp) > 0 else 0.0
    f1_t = (2.0 * prec_t * rec_t / (prec_t + rec_t)) if (prec_t + rec_t) > 0 else 0.0

    return {
        "roc_auc": float(roc_auc),
        "pr_auc": float(pr_auc),
        "brier_score": float(brier),
        "ece": float(ece),
        "threshold": float(threshold),
        "confusion_matrix": {
            "tp": tp,
            "fp": fp,
            "tn": tn,
            "fn": fn,
            "accuracy": float(accuracy),
            "precision": float(prec_t),
            "recall": float(rec_t),
            "specificity": float(spec_t),
            "f1": float(f1_t),
        },
        "roc_curve": {"fpr": fpr_list, "tpr": tpr_list, "thresholds": roc_thresholds},
        "pr_curve": {"recall": recall_list, "precision": precision_list, "thresholds": pr_thresholds},
        "calibration_bins": cal_bins,
        "n_obs": n,
        "prevalence": n_pos / float(n),
    }


class BiostatsEngine:
    """Namespace wrapper exposing all biostatistics, survival, GLM, and ML calibration routines."""

    mann_whitney_u = staticmethod(mann_whitney_u)
    wilcoxon_signed_rank = staticmethod(wilcoxon_signed_rank)
    kruskal_wallis = staticmethod(kruskal_wallis)
    fisher_exact_2x2 = staticmethod(fisher_exact_2x2)
    clopper_pearson_ci = staticmethod(clopper_pearson_ci)
    adjust_pvalues = staticmethod(adjust_pvalues)
    logistic_regression_irls = staticmethod(logistic_regression_irls)
    poisson_regression_irls = staticmethod(poisson_regression_irls)
    kaplan_meier = staticmethod(kaplan_meier)
    log_rank_test = staticmethod(log_rank_test)
    shapiro_wilk_approx = staticmethod(shapiro_wilk_approx)
    levene_test = staticmethod(levene_test)
    compute_vif = staticmethod(compute_vif)
    bootstrap_ci = staticmethod(bootstrap_ci)
    roc_pr_calibration_metrics = staticmethod(roc_pr_calibration_metrics)
