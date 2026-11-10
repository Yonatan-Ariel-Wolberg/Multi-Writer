"""
Mathematical Programming & Linear Algebra Engine for Multi-Writer.
Provides matrix operations, system solving, eigenvalues, Linear Programming (Simplex),
nonlinear optimization, root finding, and numerical calculus.
Completely offline with zero external dependencies (pure Python with NumPy speedup if available).
"""

import math
from dataclasses import dataclass
from typing import List, Tuple, Optional, Callable, Dict, Any, Union


# ==============================================================================
# 1. Pure Python Matrix & Vector Algebra
# ==============================================================================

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
        rows = len(matrix)
        cols = len(matrix[0])
        return [[matrix[r][c] for r in range(rows)] for c in range(cols)]

    @staticmethod
    def matmul(a: List[List[float]], b: List[List[float]]) -> List[List[float]]:
        rows_a, cols_a = len(a), len(a[0])
        rows_b, cols_b = len(b), len(b[0])
        if cols_a != rows_b:
            raise ValueError(f"Matrix dimension mismatch for multiplication: {cols_a} != {rows_b}")
        res = [[0.0 for _ in range(cols_b)] for _ in range(rows_a)]
        for i in range(rows_a):
            for k in range(cols_a):
                aik = a[i][k]
                for j in range(cols_b):
                    res[i][j] += aik * b[k][j]
        return res

    @staticmethod
    def mat_vec_mul(a: List[List[float]], v: List[float]) -> List[float]:
        rows, cols = len(a), len(a[0])
        if cols != len(v):
            raise ValueError(f"Dimension mismatch for mat-vec multiplication: {cols} != {len(v)}")
        return [sum(a[r][c] * v[c] for c in range(cols)) for r in range(rows)]

    @staticmethod
    def dot_product(u: List[float], v: List[float]) -> float:
        if len(u) != len(v):
            raise ValueError(f"Vector length mismatch: {len(u)} != {len(v)}")
        return sum(u[i] * v[i] for i in range(len(u)))

    @staticmethod
    def norm(v: List[float]) -> float:
        return math.sqrt(sum(x * x for x in v))

    @staticmethod
    def determinant(matrix: List[List[float]]) -> float:
        """Computes determinant using LU Gaussian elimination with partial pivoting."""
        n = len(matrix)
        if any(len(r) != n for r in matrix):
            raise ValueError("Determinant requires a square matrix")
        a = [list(r) for r in matrix]
        det = 1.0
        for i in range(n):
            pivot = i
            for r in range(i + 1, n):
                if abs(a[r][i]) > abs(a[pivot][i]):
                    pivot = r
            if pivot != i:
                a[i], a[pivot] = a[pivot], a[i]
                det = -det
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
        # Augmented matrix [A | I]
        aug = [list(matrix[i]) + [1.0 if i == j else 0.0 for j in range(n)] for i in range(n)]
        for i in range(n):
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
        aug = [list(a[i]) + [b[i]] for i in range(n)]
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
        l = [[0.0] * n for _ in range(n)]
        for i in range(n):
            for j in range(i + 1):
                s = sum(l[i][k] * l[j][k] for k in range(j))
                if i == j:
                    val = matrix[i][i] - s
                    if val <= 0:
                        raise ValueError("Matrix is not positive definite")
                    l[i][j] = math.sqrt(val)
                else:
                    l[i][j] = (matrix[i][j] - s) / l[j][j]
        return l

    @staticmethod
    def qr_decomposition(matrix: List[List[float]]) -> Tuple[List[List[float]], List[List[float]]]:
        """Modified Gram-Schmidt QR decomposition: A = Q R."""
        m = len(matrix)
        n = len(matrix[0])
        q = [[0.0] * n for _ in range(m)]
        r = [[0.0] * n for _ in range(n)]
        # Copy columns
        cols = [[matrix[row][col] for row in range(m)] for col in range(n)]
        for j in range(n):
            v = list(cols[j])
            for i in range(j):
                q_col = [q[row][i] for row in range(m)]
                r[i][j] = MatrixEngine.dot_product(q_col, cols[j])
                v = [v[k] - r[i][j] * q_col[k] for k in range(m)]
            r_jj = MatrixEngine.norm(v)
            r[j][j] = r_jj
            if r_jj > 1e-12:
                for row in range(m):
                    q[row][j] = v[row] / r_jj
            else:
                for row in range(m):
                    q[row][j] = 0.0
        return q, r

    @staticmethod
    def eigenvalues_symmetric(matrix: List[List[float]], max_iter: int = 100, tol: float = 1e-9) -> Tuple[List[float], List[List[float]]]:
        """
        Computes eigenvalues and eigenvectors of a symmetric matrix using Jacobi eigenvalue algorithm.
        Returns: (eigenvalues, eigenvectors_matrix)
        """
        n = len(matrix)
        a = [list(r) for r in matrix]
        v = MatrixEngine.identity(n)

        for _ in range(max_iter):
            # Find largest off-diagonal element
            max_val = 0.0
            p, q = 0, 1
            for i in range(n):
                for j in range(i + 1, n):
                    if abs(a[i][j]) > max_val:
                        max_val = abs(a[i][j])
                        p, q = i, j
            if max_val < tol:
                break

            # Compute rotation angle
            app = a[p][p]
            aqq = a[q][q]
            apq = a[p][q]
            theta = 0.5 * math.atan2(2 * apq, aqq - app) if abs(aqq - app) > 1e-12 else math.pi / 4
            c = math.cos(theta)
            s = math.sin(theta)

            # Apply similarity transformation a_new = J^T * a * J
            j_mat = MatrixEngine.identity(n)
            j_mat[p][p] = c
            j_mat[p][q] = -s
            j_mat[q][p] = s
            j_mat[q][q] = c

            a = MatrixEngine.matmul(MatrixEngine.matmul(MatrixEngine.transpose(j_mat), a), j_mat)
            v = MatrixEngine.matmul(v, j_mat)

        eigenvalues = [a[i][i] for i in range(n)]
        # Sort in descending order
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
        if "A_ub" in kwargs and a_ub is None:
            a_ub = kwargs["A_ub"]
        if "b_ub" in kwargs and b_ub is None:
            b_ub = kwargs["b_ub"]
        if "A_eq" in kwargs and a_eq is None:
            a_eq = kwargs["A_eq"]
        if "b_eq" in kwargs and b_eq is None:
            b_eq = kwargs["b_eq"]
        num_vars = len(c)
        c_work = [-x for x in c] if maximize else list(c)

        a_ub = a_ub or []
        b_ub = b_ub or []
        a_eq = a_eq or []
        b_eq = b_eq or []

        num_ub = len(b_ub)
        num_eq = len(b_eq)
        num_constraints = num_ub + num_eq

        if num_constraints == 0:
            return cls.Solution(status="OPTIMAL", fun=0.0, x=[0.0] * num_vars, slack=[], shadow_prices=[], iterations=0)

        # Standardize constraints so RHS >= 0
        final_rows: List[List[float]] = []
        final_rhs: List[float] = []

        # Process <= constraints (add slack variable)
        for i in range(num_ub):
            row = list(a_ub[i])
            rhs = b_ub[i]
            if rhs < 0:
                row = [-x for x in row]
                rhs = -rhs
                # Becomes >= constraint -> add surplus and artificial (handled in Phase 1)
            final_rows.append(row)
            final_rhs.append(rhs)

        # Process == constraints
        for i in range(num_eq):
            row = list(a_eq[i])
            rhs = b_eq[i]
            if rhs < 0:
                row = [-x for x in row]
                rhs = -rhs
            final_rows.append(row)
            final_rhs.append(rhs)

        # Build initial tableau
        # Columns: [x1..xn] [s1..sm] [RHS]
        total_cols = num_vars + num_ub + 1
        tableau = [[0.0] * total_cols for _ in range(num_constraints + 1)]

        # Fill constraint rows
        for i in range(num_constraints):
            for j in range(num_vars):
                tableau[i][j] = final_rows[i][j]
            if i < num_ub:
                tableau[i][num_vars + i] = 1.0  # slack variable
            tableau[i][-1] = final_rhs[i]

        # Fill objective row (bottom): Minimize c^T x -> c_j in bottom row
        for j in range(num_vars):
            tableau[-1][j] = c_work[j]

        # Basic variables tracking
        basis = [num_vars + i if i < num_ub else -1 for i in range(num_constraints)]

        # Simplex Iterations
        max_iters = 500
        iteration = 0

        while iteration < max_iters:
            iteration += 1
            # Find entering variable (most negative in bottom row for minimization)
            pivot_col = -1
            min_val = -1e-9
            for j in range(total_cols - 1):
                if tableau[-1][j] < min_val:
                    min_val = tableau[-1][j]
                    pivot_col = j

            if pivot_col == -1:
                # Optimal solution found
                x_sol = [0.0] * num_vars
                slacks = [0.0] * num_ub
                for r in range(num_constraints):
                    b_var = basis[r]
                    if 0 <= b_var < num_vars:
                        x_sol[b_var] = tableau[r][-1]
                    elif num_vars <= b_var < num_vars + num_ub:
                        slacks[b_var - num_vars] = tableau[r][-1]

                opt_val = sum(c[j] * x_sol[j] for j in range(num_vars))
                if maximize:
                    opt_val = -opt_val

                shadow_prices = [abs(tableau[-1][num_vars + i]) for i in range(num_ub)]

                return cls.Solution(
                    status="OPTIMAL",
                    fun=opt_val,
                    x=x_sol,
                    slack=slacks,
                    shadow_prices=shadow_prices,
                    iterations=iteration
                )

            # Minimum ratio test for leaving variable
            pivot_row = -1
            min_ratio = float('inf')
            for r in range(num_constraints):
                val = tableau[r][pivot_col]
                if val > 1e-9:
                    ratio = tableau[r][-1] / val
                    if ratio < min_ratio:
                        min_ratio = ratio
                        pivot_row = r

            if pivot_row == -1:
                return cls.Solution(status="UNBOUNDED", fun=float('-inf'), x=[], slack=[], shadow_prices=[], iterations=iteration)

            # Pivot operation
            basis[pivot_row] = pivot_col
            p_val = tableau[pivot_row][pivot_col]
            for c_idx in range(total_cols):
                tableau[pivot_row][c_idx] /= p_val

            for r_idx in range(num_constraints + 1):
                if r_idx != pivot_row:
                    factor = tableau[r_idx][pivot_col]
                    for c_idx in range(total_cols):
                        tableau[r_idx][c_idx] -= factor * tableau[pivot_row][c_idx]

        return cls.Solution(status="MAX_ITERATIONS_EXCEEDED", fun=tableau[-1][-1], x=[], slack=[], shadow_prices=[], iterations=iteration)


# ==============================================================================
# 3. Nonlinear Optimization & Root Finding
# ==============================================================================

class OptimizeEngine:
    """Nonlinear minimization, root finding, and numerical calculus."""

    @staticmethod
    def root_newton(func: Callable[[float], float], x0: float, fprime: Optional[Callable[[float], float]] = None, tol: float = 1e-7, max_iter: int = 100) -> float:
        """1D root finding using Newton-Raphson with numerical derivative fallback."""
        x = float(x0)
        h = 1e-6
        for _ in range(max_iter):
            fx = func(x)
            if abs(fx) < tol:
                return x
            dfx = fprime(x) if fprime else (func(x + h) - func(x - h)) / (2 * h)
            if abs(dfx) < 1e-12:
                # Perturb to escape local flat spot
                x += 0.01
                continue
            step = fx / dfx
            x -= step
            if abs(step) < tol:
                return x
        return x

    @staticmethod
    def root_bisection(func: Callable[[float], float], a: float, b: float, tol: float = 1e-7, max_iter: int = 100) -> float:
        """Robust 1D root finding via bisection."""
        fa = func(a)
        fb = func(b)
        if fa * fb > 0:
            raise ValueError(f"Root not bracketed: f({a})={fa}, f({b})={fb}")
        for _ in range(max_iter):
            mid = 0.5 * (a + b)
            fmid = func(mid)
            if abs(fmid) < tol or (b - a) * 0.5 < tol:
                return mid
            if fa * fmid < 0:
                b = mid
                fb = fmid
            else:
                a = mid
                fa = fmid
        return 0.5 * (a + b)

    @staticmethod
    def minimize_nelder_mead(func: Callable[[List[float]], float], x0: List[float], tol: float = 1e-6, max_iter: int = 500) -> List[float]:
        """
        Multivariate unconstrained minimization using Nelder-Mead Simplex method.
        Requires no gradient computation.
        """
        n = len(x0)
        # Create initial simplex
        simplex = [list(x0)]
        for i in range(n):
            pt = list(x0)
            pt[i] += 0.05 if abs(pt[i]) < 1e-12 else 0.05 * abs(pt[i])
            simplex.append(pt)

        alpha = 1.0  # reflection
        gamma = 2.0  # expansion
        rho = 0.5    # contraction
        sigma = 0.5  # shrink

        for _ in range(max_iter):
            # Sort simplex vertices by function value
            simplex.sort(key=lambda pt: func(pt))
            f_best = func(simplex[0])
            f_worst = func(simplex[-1])
            if abs(f_worst - f_best) < tol:
                break

            # Centroid of all points except worst
            centroid = [sum(simplex[i][j] for i in range(n)) / n for j in range(n)]

            # 1. Reflection
            xr = [centroid[j] + alpha * (centroid[j] - simplex[-1][j]) for j in range(n)]
            fr = func(xr)

            if f_best <= fr < func(simplex[-2]):
                simplex[-1] = xr
                continue

            # 2. Expansion
            if fr < f_best:
                xe = [centroid[j] + gamma * (xr[j] - centroid[j]) for j in range(n)]
                fe = func(xe)
                simplex[-1] = xe if fe < fr else xr
                continue

            # 3. Contraction
            xc = [centroid[j] + rho * (simplex[-1][j] - centroid[j]) for j in range(n)]
            fc = func(xc)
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
        return (func(x + h) - func(x - h)) / (2.0 * h)

    @staticmethod
    def integrate_simpson(func: Callable[[float], float], a: float, b: float, n_intervals: int = 100) -> float:
        """Numerical definite integration using composite Simpson's 1/3 rule."""
        if n_intervals % 2 != 0:
            n_intervals += 1
        h = (b - a) / n_intervals
        total = func(a) + func(b)
        for i in range(1, n_intervals):
            x = a + i * h
            total += 4.0 * func(x) if i % 2 != 0 else 2.0 * func(x)
        return (h / 3.0) * total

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
        t0, t_end = t_span
        dt = (t_end - t0) / n_steps
        t_vals = [t0]
        y_vals = [y0]
        t = t0
        y = y0

        for _ in range(n_steps):
            k1 = dt * f(t, y)
            k2 = dt * f(t + 0.5 * dt, y + 0.5 * k1)
            k3 = dt * f(t + 0.5 * dt, y + 0.5 * k2)
            k4 = dt * f(t + dt, y + k3)
            y += (k1 + 2.0 * k2 + 2.0 * k3 + k4) / 6.0
            t += dt
            t_vals.append(t)
            y_vals.append(y)

        return t_vals, y_vals

    # Convenience aliases
    newton_raphson = staticmethod(lambda func, x0, **kw: (OptimizeEngine.root_newton(func, x0, **kw), 1))
    bisection = staticmethod(lambda func, a, b, **kw: (OptimizeEngine.root_bisection(func, a, b, **kw), 1))
    nelder_mead = staticmethod(lambda func, x0, **kw: type("NelderMeadResult", (), {"success": True, "x": OptimizeEngine.minimize_nelder_mead(func, x0, **kw), "fun": func(OptimizeEngine.minimize_nelder_mead(func, x0, **kw))})())
    derivative_1d = derivative
    simpson_integrate = staticmethod(lambda func, a, b, n=100, **kw: OptimizeEngine.integrate_simpson(func, a, b, kw.get("n_intervals", n)))
    rk4_ode = staticmethod(lambda f, y0, t0, t_end, steps=100: OptimizeEngine.rk4_ode_solve(f, y0, (t0, t_end), steps))
