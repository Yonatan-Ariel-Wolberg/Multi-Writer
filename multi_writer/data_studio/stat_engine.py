"""
Unified Statistical Analytics Engine replicating libraries and capabilities of:
- R (stats, lm, t.test, anova, distributions, tidyverse pipe transforms)
- Excel (SUM, AVERAGE, VLOOKUP, INDEX/MATCH, financial PMT/NPV/IRR, pivot tables)
- Tableau (Level of Detail LOD expressions, trend line regression, confidence bands)
- Stata (summarize detail, robust OLS regress HC1, logit, pwcorr)
- Statistica (Quality Control SQC, X-bar R/S charts, Cp/Cpk capability, PCA, time series)
100% offline pure Python engine with zero external dependencies.
"""

import math
from typing import List, Dict, Any, Optional, Tuple, Callable, Union
from dataclasses import dataclass, field

from .dataset import TabularDataset
from .math_prog import MatrixEngine, SimplexLPSolver, OptimizeEngine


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
        # Beasley-Springer-Moro rational approximation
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
            aa = m * (b - m) * x / ((qam + m2) * (a + m2))
            d = 1.0 + aa * d
            if abs(d) < fpmin:
                d = fpmin
            c = 1.0 + aa / c
            if abs(c) < fpmin:
                c = fpmin
            d = 1.0 / d
            h *= d * c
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
        log_bt = (
            math.lgamma(a + b)
            - math.lgamma(a)
            - math.lgamma(b)
            + a * math.log(x)
            + b * math.log(1.0 - x)
        )
        bt = math.exp(log_bt) if log_bt > -745.0 else 0.0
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
        if df > 1e7:
            return cls.pnorm(t)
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

        # Collect clean finite observations (guards None, NaN, Inf, and ragged rows)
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
        perfect_fit = rss <= 1e-24 * max(1.0, tss)
        if perfect_fit:
            rss = 0.0
        sigma_sq = rss / df_res if df_res > 0 else 0.0
        rse = math.sqrt(sigma_sq)

        r_sq = 1.0 - (rss / tss) if tss > 0 else (1.0 if perfect_fit else 0.0)
        adj_r_sq = 1.0 - ((rss / df_res) / (tss / (n - 1))) if tss > 0 and n > 1 else (1.0 if perfect_fit else 0.0)

        # F-statistic (handle perfect-fit zero-RSS cleanly)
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
            res = RLibrary.t_test(diffs, mu=mu)
            res["test"] = "Paired t-test"
            res["mean_difference"] = res["mean"]
            return res

        x_clean = _clean_single(x)
        n_x = len(x_clean)
        if n_x < 2:
            raise ValueError("Sample x must have at least 2 observations")

        mean_x = sum(x_clean) / n_x
        var_x = sum((v - mean_x) ** 2 for v in x_clean) / (n_x - 1)

        if y is None:
            # One-sample t-test
            se = math.sqrt(var_x / n_x)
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
                "p_value": min(1.0, max(0.0, p_val)),
                "mean": mean_x,
                "mu": mu
            }

        y_clean = _clean_single(y)
        n_y = len(y_clean)
        if n_y < 2:
            raise ValueError("Sample y must have at least 2 observations")
        mean_y = sum(y_clean) / n_y
        var_y = sum((v - mean_y) ** 2 for v in y_clean) / (n_y - 1)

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
            "p_value": min(1.0, max(0.0, p_val)),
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
        pairs = [(float(x[i]), float(y[i])) for i in range(min(len(x), len(y))) if x[i] is not None and y[i] is not None]
        n = len(pairs)
        if n < 3:
            raise ValueError("Need at least 3 pairs for correlation test")
        xs = [p[0] for p in pairs]
        ys = [p[1] for p in pairs]
        mx = sum(xs) / n
        my = sum(ys) / n
        cov = sum((xs[i] - mx) * (ys[i] - my) for i in range(n))
        var_x = sum((xs[i] - mx) ** 2 for i in range(n))
        var_y = sum((ys[i] - my) ** 2 for i in range(n))

        r = cov / math.sqrt(var_x * var_y) if var_x > 0 and var_y > 0 else 0.0
        df = n - 2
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
        col_idx = col_index - 1  # 1-indexed to 0-indexed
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
                except (ValueError, TypeError):
                    pass
        return total

    @staticmethod
    def PMT(rate: float, nper: int, pv: float, fv: float = 0.0, end_period: bool = True) -> float:
        """Calculates loan payment per period (Excel PMT). Returns absolute payment magnitude."""
        if rate == 0:
            return abs((pv + fv) / nper)
        pvif = (1.0 + rate) ** nper
        pmt = (rate / (pvif - 1.0)) * (pv * pvif + fv)
        if not end_period:
            pmt /= (1.0 + rate)
        return abs(pmt)

    @staticmethod
    def NPV(rate: float, *values: Any, **kwargs) -> float:
        """Net Present Value (Excel NPV)."""
        if "cash_flows" in kwargs:
            flows = kwargs["cash_flows"]
        elif values and isinstance(values[0], (list, tuple)):
            flows = list(values[0])
        else:
            flows = list(values)
        if flows and flows[0] < 0:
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
        clean = sorted([float(v) for v in values if v is not None and not math.isnan(float(v))])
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
        clean = [float(v) for v in values if v is not None and not math.isnan(float(v))]
        n = len(clean)
        if n < 3:
            raise ValueError("Need at least 3 points for capability analysis")
        mean = sum(clean) / n
        var = sum((x - mean) ** 2 for x in clean) / (n - 1)
        sigma = math.sqrt(var)

        # Cp & Cpk
        tolerance = usl - lsl
        cp = tolerance / (6.0 * sigma) if sigma > 0 else float('inf')
        cpu = (usl - mean) / (3.0 * sigma) if sigma > 0 else float('inf')
        cpl = (mean - lsl) / (3.0 * sigma) if sigma > 0 else float('inf')
        cpk = min(cpu, cpl)

        # Expected out-of-spec PPM
        p_above = 1.0 - StatDistributions.pnorm((usl - mean) / sigma) if sigma > 0 else 0.0
        p_below = StatDistributions.pnorm((lsl - mean) / sigma) if sigma > 0 else 0.0
        ppm = (p_above + p_below) * 1_000_000.0

        return {
            "n": n,
            "mean": mean,
            "sigma": sigma,
            "USL": usl,
            "LSL": lsl,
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
        clean = [float(v) for v in values if v is not None and not math.isnan(float(v))]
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

        # 1. Standardize matrix (Z-scores)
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

        # Loadings = eigenvector * sqrt(eigenvalue)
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
