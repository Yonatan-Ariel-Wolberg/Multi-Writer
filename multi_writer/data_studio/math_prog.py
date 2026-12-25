"""
Multi-Writer — InferLab: Mathematical Programming & Linear Algebra Engine
==============================================================================
Module:       multi_writer.data_studio.math_prog
Layer:        Data Studio — InferLab Numerical Core
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib (math, dataclasses, typing); optional
              `scipy.optimize.linprog` (HiGHS)

Purpose:
    Provides offline linear algebra (`MatrixEngine`), linear programming
    (`SimplexLPSolver`), and nonlinear optimization / root-finding / numerical
    calculus (`OptimizeEngine`) backing InferLab OLS/HC1/IRLS normal equations,
    PCA eigendecomposition, and IRR solvers.

Security & Rootless Invariants:
    - Strictly offline pure-Python numerical algorithms (Modified Gram-Schmidt
      QR, partial-pivoting LU, Jacobi rotations, Two-Phase Simplex with Bland's
      anti-cycling rule) with zero dynamic code evaluation and zero GUI imports.

Key Exports:
    - `MatrixEngine`, `SimplexLPSolver`, `OptimizeEngine`
"""

import math
from dataclasses import dataclass
from typing import List, Tuple, Optional, Callable, Dict, Any, Union, Sequence


# ==============================================================================
# 1. Pure Python Matrix & Vector Algebra
# ==============================================================================

_MAX_NUMERICAL_STEPS = 1_000_000


def _require_finite_float(val: Any, name: str = "value") -> float:
    if isinstance(val, bool) or val is None:
        raise ValueError(f"{name} must be a finite numeric value, got {val!r}")
    try:
        fv = float(val)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{name} must be a finite numeric value, got {val!r}") from exc
    if not math.isfinite(fv):
        raise ValueError(f"{name} must be finite (got {val!r})")
    return fv


def _require_step_count(val: Any, name: str = "n_intervals", max_steps: int = _MAX_NUMERICAL_STEPS) -> int:
    if isinstance(val, bool) or not isinstance(val, int):
        raise ValueError(f"{name} must be a non-bool integer in [1, {max_steps}], got {val!r}")
    if val < 1 or val > max_steps:
        raise ValueError(f"{name} must be in [1, {max_steps}], got {val!r}")
    return val


def _validate_finite_vector(vec: Sequence[Any], name: str = "vector") -> List[float]:
    return [_require_finite_float(x, f"{name}[{i}]") for i, x in enumerate(vec)]


def _validate_finite_matrix(matrix: Sequence[Sequence[Any]], name: str = "matrix") -> List[List[float]]:
    if not matrix:
        return []
    out: List[List[float]] = []
    cols = len(matrix[0])
    for r_idx, row in enumerate(matrix):
        if len(row) != cols:
            raise ValueError(f"{name} has inconsistent row lengths at row {r_idx}")
        out.append([_require_finite_float(v, f"{name}[{r_idx}][{c_idx}]") for c_idx, v in enumerate(row)])
    return out


class MatrixEngine:
    """High-precision matrix algebra and linear system solver."""

    @staticmethod
    def zeros(rows: int, cols: int) -> List[List[float]]:
        return [[0.0 for _ in range(cols)] for _ in range(rows)]

    @staticmethod
    def identity(n: int) -> List[List[float]]:
        mat = [[0.0 for _ in range(n)] for _ in range(n)]
        for i in range(n):
            mat[i][i] = 1.0
        return mat

    @staticmethod
    def transpose(matrix: List[List[float]]) -> List[List[float]]:
        if not matrix or not matrix[0]:
            return []
        mat = _validate_finite_matrix(matrix, "matrix")
        rows = len(mat)
        cols = len(mat[0])
        return [[mat[r][c] for r in range(rows)] for c in range(cols)]

    @staticmethod
    def matmul(a: List[List[float]], b: List[List[float]]) -> List[List[float]]:
        if not a or not a[0] or not b or not b[0]:
            raise ValueError("Matrix multiplication requires non-empty matrices")
        ma = _validate_finite_matrix(a, "a")
        mb = _validate_finite_matrix(b, "b")
        rows_a, cols_a = len(ma), len(ma[0])
        rows_b, cols_b = len(mb), len(mb[0])
        if cols_a != rows_b:
            raise ValueError(f"Matrix dimension mismatch for multiplication: {cols_a} != {rows_b}")
        res = [[0.0 for _ in range(cols_b)] for _ in range(rows_a)]
        # Iterate in i-k-j order so a[i][k] is hoisted and row b[k] is traversed contiguously
        for i in range(rows_a):
            for k in range(cols_a):
                aik = ma[i][k]
                for j in range(cols_b):
                    res[i][j] += aik * mb[k][j]
        return res

    @staticmethod
    def mat_vec_mul(a: List[List[float]], v: List[float]) -> List[float]:
        if not a or not a[0]:
            raise ValueError("mat_vec_mul requires a non-empty matrix")
        ma = _validate_finite_matrix(a, "a")
        vv = _validate_finite_vector(v, "v")
        rows, cols = len(ma), len(ma[0])
        if cols != len(vv):
            raise ValueError(f"Dimension mismatch for mat-vec multiplication: {cols} != {len(vv)}")
        return [sum(ma[r][c] * vv[c] for c in range(cols)) for r in range(rows)]

    @staticmethod
    def dot_product(u: List[float], v: List[float]) -> float:
        uu = _validate_finite_vector(u, "u")
        vv = _validate_finite_vector(v, "v")
        if len(uu) != len(vv):
            raise ValueError(f"Vector length mismatch: {len(uu)} != {len(vv)}")
        return sum(uu[i] * vv[i] for i in range(len(uu)))

    @staticmethod
    def norm(v: List[float]) -> float:
        vv = _validate_finite_vector(v, "v")
        if not vv:
            return 0.0
        res = math.hypot(*vv)
        if not math.isfinite(res):
            raise ValueError("Vector Euclidean norm overflowed to a non-finite value")
        return res

    @staticmethod
    def determinant(matrix: List[List[float]]) -> float:
        """Computes determinant using LU Gaussian elimination with partial pivoting."""
        n = len(matrix)
        if any(len(r) != n for r in matrix):
            raise ValueError("Determinant requires a square matrix")
        a = _validate_finite_matrix(matrix, "matrix")
        det = 1.0
        for i in range(n):
            # Partial pivoting maximizes |pivot| in column i to limit rounding error
            pivot = i
            for r in range(i + 1, n):
                if abs(a[r][i]) > abs(a[pivot][i]):
                    pivot = r
            if pivot != i:
                a[i], a[pivot] = a[pivot], a[i]
                # Each row interchange flips the sign of the determinant
                det = -det
            # Treat near-zero pivot as rank-deficient/singular
            if abs(a[i][i]) < 1e-12:
                return 0.0
            det *= a[i][i]
            for r in range(i + 1, n):
                factor = a[r][i] / a[i][i]
                for c in range(i + 1, n):
                    a[r][c] -= factor * a[i][c]
        return det

    @staticmethod
    def inverse(matrix: List[List[float]]) -> List[List[float]]:
        """Computes inverse using Gauss-Jordan elimination with partial pivoting."""
        n = len(matrix)
        if any(len(r) != n for r in matrix):
            raise ValueError("Inverse requires a square matrix")
        clean_mat = _validate_finite_matrix(matrix, "matrix")
        # Augmented matrix [A | I]; Gauss-Jordan reduces left block to I so right block becomes A^-1
        aug = [list(clean_mat[i]) + [1.0 if i == j else 0.0 for j in range(n)] for i in range(n)]
        for i in range(n):
            # Partial pivoting avoids dividing by tiny pivots and improves numerical conditioning
            pivot = i
            for r in range(i + 1, n):
                if abs(aug[r][i]) > abs(aug[pivot][i]):
                    pivot = r
            if abs(aug[pivot][i]) < 1e-12:
                raise ValueError("Matrix is singular and cannot be inverted")
            if pivot != i:
                aug[i], aug[pivot] = aug[pivot], aug[i]
            diag_val = aug[i][i]
            for c in range(2 * n):
                aug[i][c] /= diag_val
            # Eliminate both above and below the pivot so no back-substitution pass is required
            for r in range(n):
                if r != i:
                    factor = aug[r][i]
                    for c in range(2 * n):
                        aug[r][c] -= factor * aug[i][c]
        return [[aug[r][c + n] for c in range(n)] for r in range(n)]

    @staticmethod
    def solve_linear_system(a: List[List[float]], b: List[float]) -> List[float]:
        """Solves Ax = b using Gaussian elimination with back-substitution."""
        n = len(a)
        if len(b) != n or any(len(r) != n for r in a):
            raise ValueError("Dimension mismatch in linear system")
        ma = _validate_finite_matrix(a, "a")
        vb = _validate_finite_vector(b, "b")
        aug = [list(ma[i]) + [vb[i]] for i in range(n)]
        # Forward elimination
        for i in range(n):
            pivot = i
            for r in range(i + 1, n):
                if abs(aug[r][i]) > abs(aug[pivot][i]):
                    pivot = r
            if abs(aug[pivot][i]) < 1e-12:
                raise ValueError("System matrix is singular")
            if pivot != i:
                aug[i], aug[pivot] = aug[pivot], aug[i]
            for r in range(i + 1, n):
                factor = aug[r][i] / aug[i][i]
                for c in range(i, n + 1):
                    aug[r][c] -= factor * aug[i][c]
        # Back substitution
        x = [0.0] * n
        for i in range(n - 1, -1, -1):
            s = aug[i][n] - sum(aug[i][j] * x[j] for j in range(i + 1, n))
            x[i] = s / aug[i][i]
        return x

    @staticmethod
    def cholesky(matrix: List[List[float]]) -> List[List[float]]:
        """Cholesky decomposition A = L L^T for symmetric positive-definite matrix."""
        n = len(matrix)
        if any(len(r) != n for r in matrix):
            raise ValueError("Cholesky requires a square matrix")
        mat = _validate_finite_matrix(matrix, "matrix")
        l = [[0.0] * n for _ in range(n)]
        for i in range(n):
            for j in range(i + 1):
                s = sum(l[i][k] * l[j][k] for k in range(j))
                if i == j:
                    val = mat[i][i] - s
                    # Positive-definite matrices strictly require positive Schur complements before sqrt
                    if val <= 0:
                        raise ValueError("Matrix is not positive definite")
                    l[i][j] = math.sqrt(val)
                else:
                    l[i][j] = (mat[i][j] - s) / l[j][j]
        return l

    @staticmethod
    def qr_decomposition(matrix: List[List[float]]) -> Tuple[List[List[float]], List[List[float]]]:
        """True Modified Gram-Schmidt QR decomposition: A = Q R."""
        if not matrix or not matrix[0]:
            raise ValueError("QR decomposition requires a non-empty matrix")
        mat = _validate_finite_matrix(matrix, "matrix")
        m = len(mat)
        n = len(mat[0])
        q = [[0.0] * n for _ in range(m)]
        r = [[0.0] * n for _ in range(n)]
        # Working copies of columns updated in-place as each q_j is computed.
        # Modified Gram-Schmidt projects each remaining column k against the newly formed q_j
        # immediately, avoiding the catastrophic loss of orthogonality seen in Classical GS.
        v_cols = [[float(mat[row][col]) for row in range(m)] for col in range(n)]
        for j in range(n):
            r_jj = MatrixEngine.norm(v_cols[j])
            if not math.isfinite(r_jj):
                raise ValueError("QR decomposition column norm overflowed to a non-finite value")
            r[j][j] = r_jj
            if r_jj > 1e-12:
                q_j = [v_cols[j][row] / r_jj for row in range(m)]
                for row in range(m):
                    q[row][j] = q_j[row]
                # Re-orthogonalize all trailing columns in-place against q_j
                for k in range(j + 1, n):
                    r_jk = MatrixEngine.dot_product(q_j, v_cols[k])
                    if not math.isfinite(r_jk):
                        raise ValueError("QR decomposition projection overflowed to a non-finite value")
                    r[j][k] = r_jk
                    updated_col = [v_cols[k][row] - r_jk * q_j[row] for row in range(m)]
                    if not all(math.isfinite(val) for val in updated_col):
                        raise ValueError("QR decomposition residual column overflowed to a non-finite value")
                    v_cols[k] = updated_col
            else:
                # Rank-deficient column: emit zero vector instead of dividing by near-zero norm
                for row in range(m):
                    q[row][j] = 0.0
        return q, r

    @staticmethod
    def eigenvalues_symmetric(matrix: List[List[float]], max_iter: int = 100, tol: float = 1e-10) -> Tuple[List[float], List[List[float]]]:
        """
        Computes eigenvalues and eigenvectors of a symmetric matrix using O(n)-update
        Jacobi similarity rotations.
        Returns: (eigenvalues, eigenvectors_matrix)
        """
        n = len(matrix)
        if n == 0:
            return [], []
        if any(len(r) != n for r in matrix):
            raise ValueError("eigenvalues_symmetric requires a square matrix")
        a = _validate_finite_matrix(matrix, "matrix")
        if n == 1:
            return [float(a[0][0])], [[1.0]]

        v = MatrixEngine.identity(n)
        # Scale iteration ceiling quadratically with n because each Jacobi sweep visits O(n^2) pairs
        eff_max_iter = max(max_iter, 50 * n * n)

        for _ in range(eff_max_iter):
            # Classical Jacobi selects the largest off-diagonal pivot to maximize Frobenius-norm decay
            max_val = 0.0
            p, q = 0, 1
            for i in range(n):
                for j in range(i + 1, n):
                    abs_ij = abs(a[i][j])
                    if abs_ij > max_val:
                        max_val = abs_ij
                        p, q = i, j
            if max_val < tol:
                break

            # Compute Jacobi rotation angle: A' = J^T A J eliminates A'_pq = 0.
            # Using atan2(2*apq, app - aqq) handles app == aqq safely (exact +/-pi/4 rotation)
            # and matches the sign convention of the similarity transform below.
            app = a[p][p]
            aqq = a[q][q]
            apq = a[p][q]
            theta = 0.5 * math.atan2(2.0 * apq, app - aqq)
            c = math.cos(theta)
            s = math.sin(theta)

            # O(n) in-place similarity update A <- J^T A J (only rows/cols p and q change;
            # mirroring a[i][p] = a[p][i] preserves exact floating-point symmetry)
            for i in range(n):
                if i != p and i != q:
                    aip = a[i][p]
                    aiq = a[i][q]
                    new_ip = c * aip + s * aiq
                    new_iq = -s * aip + c * aiq
                    a[i][p] = a[p][i] = new_ip
                    a[i][q] = a[q][i] = new_iq

            a[p][p] = c * c * app + 2.0 * c * s * apq + s * s * aqq
            a[q][q] = s * s * app - 2.0 * c * s * apq + c * c * aqq
            # Force exact zero on the annihilated pair to eliminate residual rounding noise
            a[p][q] = a[q][p] = 0.0

            # O(n) eigenvector accumulation V <- V J so column k stays paired with a[k][k]
            for i in range(n):
                vip = v[i][p]
                viq = v[i][q]
                v[i][p] = c * vip + s * viq
                v[i][q] = -s * vip + c * viq

        eigenvalues = [a[i][i] for i in range(n)]
        # Sort eigenvalues (and corresponding eigenvector columns) descending for PCA compatibility
        order = sorted(range(n), key=lambda idx: eigenvalues[idx], reverse=True)
        sorted_vals = [eigenvalues[i] for i in order]
        sorted_vecs = [[v[row][col] for col in order] for row in range(n)]
        return sorted_vals, sorted_vecs

    # Convenience aliases
    multiply = matmul
    solve = solve_linear_system
    eigen_symmetric = eigenvalues_symmetric


# ==============================================================================
# 2. Linear Programming Engine (Two-Phase Simplex Algorithm)
# ==============================================================================

class SimplexLPSolver:
    """
    Standard Two-Phase Primal Simplex Solver for Linear Programming.
    Solves problems of the form:
        Minimize:   c^T x
        Subject to: A_ub x <= b_ub
                    A_eq x == b_eq
                    x >= 0
    """

    @dataclass
    class Solution:
        status: str  # 'OPTIMAL', 'INFEASIBLE', 'UNBOUNDED'
        fun: float  # Optimal objective value
        x: List[float]  # Optimal decision variables
        slack: List[float]  # Slack variables
        shadow_prices: List[float]  # Dual variables
        iterations: int

        @property
        def is_optimal(self) -> bool:
            return self.status == "OPTIMAL"

        @property
        def obj_value(self) -> float:
            return self.fun

    @classmethod
    def solve(
        cls,
        c: List[float],
        a_ub: Optional[List[List[float]]] = None,
        b_ub: Optional[List[float]] = None,
        a_eq: Optional[List[List[float]]] = None,
        b_eq: Optional[List[float]] = None,
        maximize: bool = False,
        **kwargs
    ) -> 'SimplexLPSolver.Solution':
        # Accept SciPy-style uppercase keyword aliases (A_ub, A_eq) alongside snake_case parameters
        if "A_ub" in kwargs and a_ub is None:
            a_ub = kwargs["A_ub"]
        if "b_ub" in kwargs and b_ub is None:
            b_ub = kwargs["b_ub"]
        if "A_eq" in kwargs and a_eq is None:
            a_eq = kwargs["A_eq"]
        if "b_eq" in kwargs and b_eq is None:
            b_eq = kwargs["b_eq"]

        c_list = [float(v) for v in c]
        a_ub_list = [[float(v) for v in r] for r in (a_ub or [])]
        b_ub_list = [float(v) for v in (b_ub or [])]
        a_eq_list = [[float(v) for v in r] for r in (a_eq or [])]
        b_eq_list = [float(v) for v in (b_eq or [])]

        # Delegate to SciPy HiGHS solver when available; otherwise use exact pure-Python Two-Phase Simplex
        try:
            return cls._solve_scipy(c_list, a_ub_list, b_ub_list, a_eq_list, b_eq_list, maximize=maximize)
        except ImportError:
            return cls._solve_pure_python(c_list, a_ub_list, b_ub_list, a_eq_list, b_eq_list, maximize=maximize)

    @classmethod
    def _solve_scipy(
        cls,
        c: List[float],
        a_ub: List[List[float]],
        b_ub: List[float],
        a_eq: List[List[float]],
        b_eq: List[float],
        maximize: bool = False,
    ) -> 'SimplexLPSolver.Solution':
        from scipy.optimize import linprog

        num_vars = len(c)
        num_ub = len(b_ub)
        # HiGHS always minimizes; negate objective coefficients for maximization and re-evaluate original c^T x below
        c_work = [-v for v in c] if maximize else list(c)

        res = linprog(
            c=c_work,
            A_ub=a_ub if a_ub else None,
            b_ub=b_ub if b_ub else None,
            A_eq=a_eq if a_eq else None,
            b_eq=b_eq if b_eq else None,
            bounds=(0.0, None),
            method="highs",
        )
        nit = int(getattr(res, "nit", 0) or 0)
        if res.status == 0 and res.x is not None:
            x_sol = [0.0 if abs(float(v)) < 1e-12 else float(v) for v in res.x]
            opt_val = sum(c[j] * x_sol[j] for j in range(num_vars))
            if num_ub > 0:
                slacks = [
                    0.0 if abs(b_ub[i] - sum(a_ub[i][j] * x_sol[j] for j in range(num_vars))) < 1e-12
                    else (b_ub[i] - sum(a_ub[i][j] * x_sol[j] for j in range(num_vars)))
                    for i in range(num_ub)
                ]
                ineqlin = getattr(res, "ineqlin", None)
                if ineqlin is not None and getattr(ineqlin, "marginals", None) is not None:
                    shadow_prices = [abs(float(m)) for m in ineqlin.marginals]
                else:
                    shadow_prices = [0.0] * num_ub
            else:
                slacks = []
                shadow_prices = []
            return cls.Solution(
                status="OPTIMAL",
                fun=opt_val,
                x=x_sol,
                slack=slacks,
                shadow_prices=shadow_prices,
                iterations=nit,
            )
        if res.status == 2:
            return cls.Solution(
                status="INFEASIBLE",
                fun=float("nan"),
                x=[],
                slack=[],
                shadow_prices=[],
                iterations=nit,
            )
        if res.status == 3:
            return cls.Solution(
                status="UNBOUNDED",
                fun=float("inf") if maximize else float("-inf"),
                x=[],
                slack=[],
                shadow_prices=[],
                iterations=nit,
            )
        return cls._solve_pure_python(c, a_ub, b_ub, a_eq, b_eq, maximize=maximize)

    @classmethod
    def _solve_pure_python(
        cls,
        c: List[float],
        a_ub: List[List[float]],
        b_ub: List[float],
        a_eq: List[List[float]],
        b_eq: List[float],
        maximize: bool = False,
    ) -> 'SimplexLPSolver.Solution':
        """Exact pure-Python Two-Phase Primal Simplex with Bland's anti-cycling rule."""
        num_vars = len(c)
        c_work = [-x for x in c] if maximize else list(c)

        num_ub = len(b_ub)
        num_eq = len(b_eq)
        num_constraints = num_ub + num_eq

        if num_constraints == 0:
            # With x >= 0 and no constraints, any negative cost allows driving x_j -> +inf (unbounded)
            if any(v < -1e-12 for v in c_work):
                return cls.Solution(
                    status="UNBOUNDED",
                    fun=float("inf") if maximize else float("-inf"),
                    x=[],
                    slack=[],
                    shadow_prices=[],
                    iterations=0,
                )
            return cls.Solution(status="OPTIMAL", fun=0.0, x=[0.0] * num_vars, slack=[], shadow_prices=[], iterations=0)

        # Build standardized constraints with RHS >= 0, tracking slack/surplus & artificials.
        # Non-negative RHS is required so the initial artificial/slack basis starts primal-feasible.
        rows_spec: List[Tuple[List[float], float, Optional[int], float, bool]] = []
        # tuple: (a_row, rhs, slack_idx_or_None, slack_sign, needs_artificial)
        for i in range(num_ub):
            row = list(a_ub[i])
            rhs = b_ub[i]
            if rhs < -1e-12:
                # Flip negative RHS into a >= constraint: surplus has coefficient -1, so an artificial
                # variable (+1) is required to provide an initial positive basic identity column
                rows_spec.append(([-v for v in row], -rhs, i, -1.0, True))
            else:
                # Standard <= constraint: slack s_i (+1) immediately forms an identity basis column
                rows_spec.append((row, max(0.0, rhs), i, 1.0, False))

        for i in range(num_eq):
            row = list(a_eq[i])
            rhs = b_eq[i]
            if rhs < -1e-12:
                row = [-v for v in row]
                rhs = -rhs
            # Equality constraints carry no slack variable and therefore always need an artificial column
            rows_spec.append((row, max(0.0, rhs), None, 0.0, True))

        num_art = sum(1 for spec in rows_spec if spec[4])
        art_start = num_vars + num_ub
        total_cols = art_start + num_art + 1  # +1 for RHS

        tableau = [[0.0] * total_cols for _ in range(num_constraints + 1)]
        basis = [-1] * num_constraints

        art_cursor = 0
        for r_idx, (a_row, rhs, s_idx, s_sign, needs_art) in enumerate(rows_spec):
            for j in range(num_vars):
                tableau[r_idx][j] = a_row[j]
            if s_idx is not None:
                tableau[r_idx][num_vars + s_idx] = s_sign
            if needs_art:
                art_col = art_start + art_cursor
                tableau[r_idx][art_col] = 1.0
                basis[r_idx] = art_col
                art_cursor += 1
            else:
                basis[r_idx] = num_vars + s_idx
            tableau[r_idx][-1] = rhs

        eps = 1e-9
        total_iters = 0
        max_iters = max(500, 10 * (num_constraints + total_cols))

        def _pivot(tab: List[List[float]], bas: List[int], pr: int, pc: int):
            bas[pr] = pc
            pv = tab[pr][pc]
            ncols = len(tab[0])
            for c_i in range(ncols):
                tab[pr][c_i] /= pv
            for r_i in range(len(tab)):
                if r_i != pr:
                    factor = tab[r_i][pc]
                    if abs(factor) > 1e-15:
                        for c_i in range(ncols):
                            tab[r_i][c_i] -= factor * tab[pr][c_i]

        def _run_simplex(tab: List[List[float]], bas: List[int], active_cols: int) -> Tuple[str, int]:
            nrows = len(tab) - 1
            iters = 0
            stagnant = 0
            prev_obj = tab[-1][-1]
            while iters < max_iters:
                iters += 1
                # Fall back to Bland's lowest-index rule after 25 stagnant pivots to guarantee anti-cycling
                use_bland = stagnant >= 25
                pivot_col = -1
                if use_bland:
                    for j in range(active_cols):
                        if tab[-1][j] < -eps:
                            pivot_col = j
                            break
                else:
                    # Dantzig's steepest reduced-cost rule converges faster on non-degenerate LPs
                    min_val = -eps
                    for j in range(active_cols):
                        if tab[-1][j] < min_val:
                            min_val = tab[-1][j]
                            pivot_col = j

                if pivot_col == -1:
                    return "OPTIMAL", iters

                # Minimum-ratio test: only strictly positive column entries bound the entering variable;
                # tie-break by smallest basic variable index per Bland's anti-cycling rule
                pivot_row = -1
                min_ratio = float("inf")
                for r in range(nrows):
                    val = tab[r][pivot_col]
                    if val > eps:
                        ratio = tab[r][-1] / val
                        if ratio < min_ratio - 1e-12 or (
                            abs(ratio - min_ratio) <= 1e-12 and pivot_row != -1 and bas[r] < bas[pivot_row]
                        ):
                            min_ratio = ratio
                            pivot_row = r

                # No positive pivot entry means the entering variable can grow arbitrarily -> UNBOUNDED
                if pivot_row == -1:
                    return "UNBOUNDED", iters

                _pivot(tab, bas, pivot_row, pivot_col)
                if abs(tab[-1][-1] - prev_obj) < 1e-12:
                    stagnant += 1
                else:
                    stagnant = 0
                    prev_obj = tab[-1][-1]

            return "MAX_ITERATIONS_EXCEEDED", iters

        # ----------------- Phase 1: Minimize sum of artificial variables -----------------
        if num_art > 0:
            for a_i in range(num_art):
                tableau[-1][art_start + a_i] = 1.0
            # Subtract each basic artificial row from the objective row to restore canonical zero reduced costs
            for r_idx in range(num_constraints):
                if basis[r_idx] >= art_start:
                    for c_i in range(total_cols):
                        tableau[-1][c_i] -= tableau[r_idx][c_i]

            p1_status, p1_iters = _run_simplex(tableau, basis, art_start + num_art)
            total_iters += p1_iters
            if p1_status != "OPTIMAL":
                return cls.Solution(status="INFEASIBLE", fun=float("nan"), x=[], slack=[], shadow_prices=[], iterations=total_iters)

            # Optimal Phase-1 objective value is -tableau[-1][-1]; any positive residual proves no feasible region exists
            if -tableau[-1][-1] > 1e-6:
                return cls.Solution(status="INFEASIBLE", fun=float("nan"), x=[], slack=[], shadow_prices=[], iterations=total_iters)

            # Drive any remaining degenerate (zero-valued) artificial variables out of the basis;
            # rows with all-zero non-artificial coefficients are redundant equations and are dropped safely
            keep_rows = []
            for r_idx in range(num_constraints):
                if basis[r_idx] >= art_start:
                    piv_col = -1
                    for j in range(art_start):
                        if abs(tableau[r_idx][j]) > eps:
                            piv_col = j
                            break
                    if piv_col != -1:
                        _pivot(tableau, basis, r_idx, piv_col)
                        keep_rows.append(r_idx)
                    # else redundant 0 == 0 row -> drop
                else:
                    keep_rows.append(r_idx)

            # Strip artificial columns and redundant rows
            new_tableau = []
            new_basis = []
            for r_idx in keep_rows:
                new_tableau.append(tableau[r_idx][:art_start] + [tableau[r_idx][-1]])
                new_basis.append(basis[r_idx])
            new_tableau.append([0.0] * (art_start + 1))
            tableau = new_tableau
            basis = new_basis
            num_constraints = len(basis)
        else:
            tableau[-1] = [0.0] * (art_start + 1)

        # ----------------- Phase 2: Minimize original (or negated) objective -----------------
        p2_cols = art_start + 1
        tableau[-1] = [0.0] * p2_cols
        for j in range(num_vars):
            tableau[-1][j] = c_work[j]
        # Zero out reduced costs for current Phase-1 basic variables so Phase 2 starts in canonical form
        for r_idx in range(num_constraints):
            b_var = basis[r_idx]
            if 0 <= b_var < art_start:
                cb = tableau[-1][b_var]
                if abs(cb) > 1e-15:
                    for c_i in range(p2_cols):
                        tableau[-1][c_i] -= cb * tableau[r_idx][c_i]

        p2_status, p2_iters = _run_simplex(tableau, basis, art_start)
        total_iters += p2_iters

        if p2_status == "UNBOUNDED":
            return cls.Solution(
                status="UNBOUNDED",
                fun=float("inf") if maximize else float("-inf"),
                x=[],
                slack=[],
                shadow_prices=[],
                iterations=total_iters,
            )
        if p2_status != "OPTIMAL":
            return cls.Solution(status=p2_status, fun=float("nan"), x=[], slack=[], shadow_prices=[], iterations=total_iters)

        x_sol = [0.0] * num_vars
        for r_idx in range(num_constraints):
            b_var = basis[r_idx]
            if 0 <= b_var < num_vars:
                val = tableau[r_idx][-1]
                x_sol[b_var] = 0.0 if abs(val) < 1e-12 else val

        opt_val = sum(c[j] * x_sol[j] for j in range(num_vars))
        slacks = [
            0.0 if abs(b_ub[i] - sum(a_ub[i][j] * x_sol[j] for j in range(num_vars))) < 1e-12
            else (b_ub[i] - sum(a_ub[i][j] * x_sol[j] for j in range(num_vars)))
            for i in range(num_ub)
        ]
        # Final reduced costs on slack columns give the dual shadow prices for A_ub x <= b_ub
        shadow_prices = [abs(tableau[-1][num_vars + i]) for i in range(num_ub)]

        return cls.Solution(
            status="OPTIMAL",
            fun=opt_val,
            x=x_sol,
            slack=slacks,
            shadow_prices=shadow_prices,
            iterations=total_iters,
        )


# ==============================================================================
# 3. Nonlinear Optimization & Root Finding
# ==============================================================================

class OptimizeEngine:
    """Nonlinear minimization, root finding, and numerical calculus."""

    @staticmethod
    def root_newton(func: Callable[[float], float], x0: float, fprime: Optional[Callable[[float], float]] = None, tol: float = 1e-7, max_iter: int = 100) -> float:
        """1D root finding using Newton-Raphson with numerical derivative fallback."""
        x = _require_finite_float(x0, "x0")
        tol_f = _require_finite_float(tol, "tol")
        if tol_f <= 0.0:
            raise ValueError(f"tol must be > 0, got {tol!r}")
        max_it = _require_step_count(max_iter, "max_iter")
        h = 1e-6
        for _ in range(max_it):
            fx = _require_finite_float(func(x), "f(x)")
            if abs(fx) < tol_f:
                return x
            # Central difference fallback provides O(h^2) derivative accuracy without analytic fprime
            dfx = _require_finite_float(
                fprime(x) if fprime else (func(x + h) - func(x - h)) / (2 * h),
                "f'(x)",
            )
            if abs(dfx) < 1e-12:
                # Perturb to escape local flat spot / stationary point instead of dividing by zero
                x += 0.01
                continue
            step = fx / dfx
            x -= step
            if not math.isfinite(x):
                raise ValueError("Newton-Raphson iterate diverged to non-finite value")
            if abs(step) < tol_f:
                return x
        return x

    @staticmethod
    def root_bisection(func: Callable[[float], float], a: float, b: float, tol: float = 1e-7, max_iter: int = 100) -> float:
        """Robust 1D root finding via bisection (underflow-safe sign comparison via math.copysign)."""
        a_f = _require_finite_float(a, "a")
        b_f = _require_finite_float(b, "b")
        tol_f = _require_finite_float(tol, "tol")
        if tol_f <= 0.0:
            raise ValueError(f"tol must be > 0, got {tol!r}")
        max_it = _require_step_count(max_iter, "max_iter")
        fa = _require_finite_float(func(a_f), "f(a)")
        fb = _require_finite_float(func(b_f), "f(b)")
        if fa == 0.0:
            return a_f
        if fb == 0.0:
            return b_f
        if math.copysign(1.0, fa) == math.copysign(1.0, fb):
            raise ValueError(f"Root not bracketed: f({a_f})={fa}, f({b_f})={fb}")
        for _ in range(max_it):
            mid = a_f + 0.5 * (b_f - a_f)
            fmid = _require_finite_float(func(mid), "f(mid)")
            if fmid == 0.0 or abs(fmid) < tol_f or abs(b_f - a_f) * 0.5 < tol_f:
                return mid
            if math.copysign(1.0, fa) != math.copysign(1.0, fmid):
                b_f = mid
                fb = fmid
            else:
                a_f = mid
                fa = fmid
        return a_f + 0.5 * (b_f - a_f)

    @staticmethod
    def minimize_nelder_mead(func: Callable[[List[float]], float], x0: List[float], tol: float = 1e-6, max_iter: int = 500) -> List[float]:
        """
        Multivariate unconstrained minimization using Nelder-Mead Simplex method.
        Requires no gradient computation.
        """
        x0_clean = _validate_finite_vector(x0, "x0")
        if not x0_clean:
            raise ValueError("x0 must be a non-empty finite vector")
        tol_f = _require_finite_float(tol, "tol")
        if tol_f <= 0.0:
            raise ValueError(f"tol must be > 0, got {tol!r}")
        max_it = _require_step_count(max_iter, "max_iter")
        n = len(x0_clean)
        # Create initial non-degenerate n+1 simplex using a 5% relative step (0.05 floor at zero)
        simplex = [list(x0_clean)]
        for i in range(n):
            pt = list(x0_clean)
            pt[i] += 0.05 if abs(pt[i]) < 1e-12 else 0.05 * abs(pt[i])
            simplex.append(pt)

        alpha = 1.0  # reflection
        gamma = 2.0  # expansion
        rho = 0.5    # contraction
        sigma = 0.5  # shrink

        for _ in range(max_it):
            # Sort simplex vertices by function value
            simplex.sort(key=lambda pt: _require_finite_float(func(pt), "f(pt)"))
            f_best = _require_finite_float(func(simplex[0]), "f_best")
            f_worst = _require_finite_float(func(simplex[-1]), "f_worst")
            if abs(f_worst - f_best) < tol_f:
                break

            # Centroid of all points except worst
            centroid = [sum(simplex[i][j] for i in range(n)) / n for j in range(n)]

            # 1. Reflection
            xr = [centroid[j] + alpha * (centroid[j] - simplex[-1][j]) for j in range(n)]
            fr = _require_finite_float(func(xr), "f(xr)")

            if f_best <= fr < _require_finite_float(func(simplex[-2]), "f(simplex[-2])"):
                simplex[-1] = xr
                continue

            # 2. Expansion
            if fr < f_best:
                xe = [centroid[j] + gamma * (xr[j] - centroid[j]) for j in range(n)]
                fe = _require_finite_float(func(xe), "f(xe)")
                simplex[-1] = xe if fe < fr else xr
                continue

            # 3. Contraction
            xc = [centroid[j] + rho * (simplex[-1][j] - centroid[j]) for j in range(n)]
            fc = _require_finite_float(func(xc), "f(xc)")
            if fc < f_worst:
                simplex[-1] = xc
                continue

            # 4. Shrink
            for i in range(1, n + 1):
                for j in range(n):
                    simplex[i][j] = simplex[0][j] + sigma * (simplex[i][j] - simplex[0][j])

        return simplex[0]

    @staticmethod
    def derivative(func: Callable[[float], float], x: float, h: float = 1e-6) -> float:
        """Central difference numerical derivative f'(x)."""
        x_f = _require_finite_float(x, "x")
        h_f = _require_finite_float(h, "h")
        if h_f <= 0.0:
            raise ValueError(f"h must be > 0, got {h!r}")
        return (_require_finite_float(func(x_f + h_f), "f(x+h)") - _require_finite_float(func(x_f - h_f), "f(x-h)")) / (2.0 * h_f)

    @staticmethod
    def integrate_simpson(func: Callable[[float], float], a: float, b: float, n_intervals: int = 100) -> float:
        """Numerical definite integration using composite Simpson's 1/3 rule."""
        a_f = _require_finite_float(a, "a")
        b_f = _require_finite_float(b, "b")
        span = b_f - a_f
        if not math.isfinite(span):
            raise ValueError(f"Integration interval (b - a) overflowed to non-finite value: a={a_f!r}, b={b_f!r}")
        n_eff = _require_step_count(n_intervals, "n_intervals")
        # Composite Simpson's 1/3 rule requires an even number of subintervals so quadratic panels pair cleanly
        if n_eff % 2 != 0:
            n_eff += 1
        h = span / n_eff
        total = _require_finite_float(func(a_f), "f(a)") + _require_finite_float(func(b_f), "f(b)")
        for i in range(1, n_eff):
            x = a_f + i * h
            fx = _require_finite_float(func(x), "f(x)")
            total += 4.0 * fx if i % 2 != 0 else 2.0 * fx
            if not math.isfinite(total):
                raise ValueError("Simpson integration accumulator overflowed to non-finite value")
        res = (h / 3.0) * total
        if not math.isfinite(res):
            raise ValueError("Simpson integration result overflowed to non-finite value")
        return res

    @staticmethod
    def rk4_ode_solve(
        f: Callable[[float, float], float],
        y0: float,
        t_span: Tuple[float, float],
        n_steps: int = 100
    ) -> Tuple[List[float], List[float]]:
        """
        Solves dy/dt = f(t, y), y(t0) = y0 using Runge-Kutta 4th Order.
        Returns: (t_points, y_points)
        """
        y0_f = _require_finite_float(y0, "y0")
        t0, t_end = _require_finite_float(t_span[0], "t0"), _require_finite_float(t_span[1], "t_end")
        span = t_end - t0
        if not math.isfinite(span):
            raise ValueError(f"ODE time span (t_end - t0) overflowed to non-finite value: t0={t0!r}, t_end={t_end!r}")
        n_eff = _require_step_count(n_steps, "n_steps")
        dt = span / n_eff
        t_vals = [t0]
        y_vals = [y0_f]
        t = t0
        y = y0_f

        for _ in range(n_eff):
            k1 = dt * _require_finite_float(f(t, y), "f(t, y)")
            k2 = dt * _require_finite_float(f(t + 0.5 * dt, y + 0.5 * k1), "f(t+dt/2, y+k1/2)")
            k3 = dt * _require_finite_float(f(t + 0.5 * dt, y + 0.5 * k2), "f(t+dt/2, y+k2/2)")
            k4 = dt * _require_finite_float(f(t + dt, y + k3), "f(t+dt, y+k3)")
            if not all(math.isfinite(k) for k in (k1, k2, k3, k4)):
                raise ValueError("RK4 stage slope overflowed to non-finite value")
            y += (k1 + 2.0 * k2 + 2.0 * k3 + k4) / 6.0
            if not math.isfinite(y):
                raise ValueError("RK4 integration diverged to non-finite value")
            t += dt
            if not math.isfinite(t):
                raise ValueError("RK4 time coordinate overflowed to non-finite value")
            t_vals.append(t)
            y_vals.append(y)

        return t_vals, y_vals

    @staticmethod
    def nelder_mead(func: Callable[[List[float]], float], x0: List[float], **kw):
        x_opt = OptimizeEngine.minimize_nelder_mead(func, x0, **kw)
        f_opt = func(x_opt)
        return type("NelderMeadResult", (), {"success": True, "x": x_opt, "fun": f_opt})()

    # Convenience aliases
    newton_raphson = staticmethod(lambda func, x0, **kw: (OptimizeEngine.root_newton(func, x0, **kw), 1))
    bisection = staticmethod(lambda func, a, b, **kw: (OptimizeEngine.root_bisection(func, a, b, **kw), 1))
    derivative_1d = derivative
    simpson_integrate = staticmethod(lambda func, a, b, n=100, **kw: OptimizeEngine.integrate_simpson(func, a, b, kw.get("n_intervals", n)))
    rk4_ode = staticmethod(lambda f, y0, t0, t_end, steps=100: OptimizeEngine.rk4_ode_solve(f, y0, (t0, t_end), steps))
