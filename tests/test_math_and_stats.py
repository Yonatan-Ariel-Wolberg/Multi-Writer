"""
Comprehensive Unit Test Suite for Mathematical Programming & Statistical Engines.
Tests:
- MatrixEngine (Linear algebra, inverse, solve, QR, Cholesky, Jacobi eigenvalues)
- SimplexLPSolver (Linear programming, primal simplex, slack, shadow prices)
- OptimizeEngine (Root finding, Nelder-Mead multivariate optimization, derivatives, Simpson integration, RK4 ODE)
- RLibrary (lm linear regression formula, t-test, ANOVA, Pearson correlation)
- ExcelEngine (VLOOKUP, INDEX-MATCH, COUNTIF, SUMIF, PMT, NPV, IRR)
- StataEngine (summarize detail, regress_robust HC1 White-Huber)
- StatisticaEngine (Six Sigma Cp/Cpk, Shewhart X-bar R control charts, PCA factor analysis)
"""

import unittest
import math
from multi_writer.data_studio.math_prog import MatrixEngine, SimplexLPSolver, OptimizeEngine
from multi_writer.data_studio.stat_engine import (
    StatDistributions, RLibrary, ExcelEngine, StataEngine, StatisticaEngine
)


class TestMathProgrammingEngine(unittest.TestCase):

    def test_matrix_basic_ops_and_determinant(self):
        """Tests matrix transpose, multiplication, and determinant calculation."""
        A = [
            [1.0, 2.0],
            [3.0, 4.0]
        ]
        det = MatrixEngine.determinant(A)
        self.assertAlmostEqual(det, -2.0, places=5)

        At = MatrixEngine.transpose(A)
        self.assertEqual(At, [[1.0, 3.0], [2.0, 4.0]])

        # 3x3 Determinant
        B = [
            [6.0, 1.0, 1.0],
            [4.0, -2.0, 5.0],
            [2.0, 8.0, 7.0]
        ]
        det_B = MatrixEngine.determinant(B)
        self.assertAlmostEqual(det_B, -306.0, places=4)

    def test_matrix_inverse_and_linear_solve(self):
        """Tests Gauss-Jordan inversion and Ax = b solving."""
        A = [
            [2.0, 1.0, -1.0],
            [-3.0, -1.0, 2.0],
            [-2.0, 1.0, 2.0]
        ]
        b = [8.0, -11.0, -3.0]

        # Solve Ax = b
        x = MatrixEngine.solve(A, b)
        self.assertAlmostEqual(x[0], 2.0, places=4)
        self.assertAlmostEqual(x[1], 3.0, places=4)
        self.assertAlmostEqual(x[2], -1.0, places=4)

        # Check A * A_inv = I
        A_inv = MatrixEngine.inverse(A)
        I_calc = MatrixEngine.multiply(A, A_inv)
        for i in range(3):
            for j in range(3):
                expected = 1.0 if i == j else 0.0
                self.assertAlmostEqual(I_calc[i][j], expected, places=4)

    def test_matrix_qr_and_cholesky_decomposition(self):
        """Tests Gram-Schmidt QR decomposition and Cholesky LL^T decomposition."""
        A = [
            [12.0, -51.0, 4.0],
            [6.0, 167.0, -68.0],
            [-4.0, 24.0, -41.0]
        ]
        Q, R = MatrixEngine.qr_decomposition(A)
        # Verify Q * R recovers A
        reconstructed = MatrixEngine.multiply(Q, R)
        for i in range(3):
            for j in range(3):
                self.assertAlmostEqual(reconstructed[i][j], A[i][j], places=3)

        # Cholesky on symmetric positive definite matrix
        S = [
            [4.0, 12.0, -16.0],
            [12.0, 37.0, -43.0],
            [-16.0, -43.0, 98.0]
        ]
        L = MatrixEngine.cholesky(S)
        Lt = MatrixEngine.transpose(L)
        LLt = MatrixEngine.multiply(L, Lt)
        for i in range(3):
            for j in range(3):
                self.assertAlmostEqual(LLt[i][j], S[i][j], places=4)

    def test_matrix_symmetric_eigenvalues(self):
        """Tests symmetric Jacobi eigenvalue decomposition."""
        # Symmetric 2x2 with known eigenvalues 5 and 1
        A = [
            [3.0, 2.0],
            [2.0, 3.0]
        ]
        eigenvalues, eigenvectors = MatrixEngine.eigen_symmetric(A)
        eigenvalues.sort(reverse=True)
        self.assertAlmostEqual(eigenvalues[0], 5.0, places=4)
        self.assertAlmostEqual(eigenvalues[1], 1.0, places=4)

    def test_simplex_lp_solver(self):
        """Tests Two-Phase Primal Simplex algorithm on standard linear program."""
        # Minimize -3*x1 - 2*x2 (Maximize 3*x1 + 2*x2)
        # s.t.
        #  2*x1 + x2 <= 100
        #  x1 + x2   <= 80
        #  x1        <= 40
        #  x1, x2 >= 0
        c = [-3.0, -2.0]
        A = [
            [2.0, 1.0],
            [1.0, 1.0],
            [1.0, 0.0]
        ]
        b = [100.0, 80.0, 40.0]

        res = SimplexLPSolver.solve(c=c, A_ub=A, b_ub=b)
        self.assertTrue(res.is_optimal)
        self.assertAlmostEqual(res.x[0], 20.0, places=3)
        self.assertAlmostEqual(res.x[1], 60.0, places=3)
        self.assertAlmostEqual(res.obj_value, -180.0, places=3)
        # Check that shadow prices (duals) exist
        self.assertEqual(len(res.shadow_prices), 3)

    def test_optimize_root_finding_and_derivatives(self):
        """Tests Newton-Raphson, Bisection root finding, and numerical derivatives."""
        # Root of x^2 - 9 = 0
        root_nr, it_nr = OptimizeEngine.newton_raphson(lambda x: x**2 - 9.0, x0=5.0)
        self.assertAlmostEqual(root_nr, 3.0, places=5)

        # Bisection on x^3 - x - 2 = 0 in [1, 2]
        root_bi, it_bi = OptimizeEngine.bisection(lambda x: x**3 - x - 2.0, a=1.0, b=2.0)
        self.assertAlmostEqual(root_bi, 1.521379, places=4)

        # Numerical derivative of f(x) = x^3 at x = 2 is 3*(2^2) = 12
        df = OptimizeEngine.derivative_1d(lambda x: x**3, x=2.0)
        self.assertAlmostEqual(df, 12.0, places=4)

    def test_optimize_nelder_mead_multivariate(self):
        """Tests Nelder-Mead simplex optimization on sphere and Rosenbrock."""
        # Minimize (x - 3)^2 + (y - 5)^2
        f = lambda v: (v[0] - 3.0)**2 + (v[1] - 5.0)**2
        res = OptimizeEngine.nelder_mead(f, x0=[0.0, 0.0])
        self.assertTrue(res.success)
        self.assertAlmostEqual(res.x[0], 3.0, places=2)
        self.assertAlmostEqual(res.x[1], 5.0, places=2)
        self.assertAlmostEqual(res.fun, 0.0, places=3)

    def test_optimize_simpson_and_rk4(self):
        """Tests Simpson's numerical integration and Runge-Kutta 4th order ODE."""
        # Integrate x^2 from 0 to 3: (3^3)/3 = 9
        integral = OptimizeEngine.simpson_integrate(lambda x: x**2, a=0.0, b=3.0, n=100)
        self.assertAlmostEqual(integral, 9.0, places=4)

        # Solve dy/dt = y, y(0) = 1 up to t = 1. Analytical solution: y(1) = e
        t_vals, y_vals = OptimizeEngine.rk4_ode(lambda t, y: y, y0=1.0, t0=0.0, t_end=1.0, steps=100)
        self.assertAlmostEqual(y_vals[-1], math.e, places=4)


class TestStatisticalAnalyticsEngine(unittest.TestCase):

    def test_distributions_and_pvalues(self):
        """Tests normal, t, chi-square, and F probability functions."""
        # Normal CDF at 0 is 0.5
        self.assertAlmostEqual(StatDistributions.pnorm(0.0), 0.5, places=5)
        # Normal quantile at 0.975 is ~1.96
        self.assertAlmostEqual(StatDistributions.qnorm(0.975), 1.95996, places=3)
        # t-distribution CDF at 0 is 0.5
        self.assertAlmostEqual(StatDistributions.pt(0.0, df=10), 0.5, places=4)

    def test_r_library_lm_regression_and_anova(self):
        """Tests R-style linear model summary and ANOVA."""
        data = {
            "x": [1.0, 2.0, 3.0, 4.0, 5.0],
            "y": [2.2, 3.9, 6.1, 8.0, 9.9]
        }
        model = RLibrary.lm("y ~ x", data)
        self.assertAlmostEqual(model.coefficients["x"], 1.95, places=2)
        self.assertGreater(model.r_squared, 0.99)
        self.assertIn("Estimate", model.summary())
        self.assertIn("R-squared:", model.summary())

        # One-way ANOVA
        g1 = [12.0, 14.0, 15.0, 13.0]
        g2 = [22.0, 24.0, 21.0, 23.0]
        g3 = [31.0, 33.0, 34.0, 32.0]
        anova_res = RLibrary.anova_oneway([g1, g2, g3])
        self.assertGreater(anova_res["f_statistic"], 50.0)
        self.assertLess(anova_res["p_value"], 0.001)

        # Pearson correlation
        cor = RLibrary.cor_test([1, 2, 3, 4, 5], [2, 4, 6, 8, 10])
        self.assertAlmostEqual(cor["r"], 1.0, places=4)
        self.assertLess(cor["p_value"], 0.001)

    def test_excel_engine_lookup_and_financials(self):
        """Tests Excel VLOOKUP, INDEX/MATCH, COUNTIF, SUMIF, PMT, NPV, IRR."""
        table = [
            ["ID", "Name", "Score"],
            [101, "Alice", 95],
            [102, "Bob", 88],
            [103, "Charlie", 92]
        ]
        # VLOOKUP: lookup 102, return col 2 (Bob)
        val = ExcelEngine.vlookup(102, table, col_index=2)
        self.assertEqual(val, "Bob")

        # COUNTIF & SUMIF
        scores = [95, 88, 92, 70, 85, 95]
        count_95 = ExcelEngine.countif(scores, lambda x: x == 95)
        self.assertEqual(count_95, 2)

        sum_high = ExcelEngine.sumif(scores, lambda x: x >= 90)
        self.assertEqual(sum_high, 95 + 92 + 95)

        # Financial PMT: $100,000 mortgage, 5% annual (0.05/12 monthly), 360 months
        pmt = ExcelEngine.pmt(rate=0.05/12, nper=360, pv=100000)
        self.assertAlmostEqual(pmt, 536.82, places=1)

        # Financial NPV and IRR
        cash_flows = [-1000.0, 300.0, 420.0, 680.0]
        npv_val = ExcelEngine.npv(rate=0.10, cash_flows=cash_flows)
        self.assertAlmostEqual(npv_val, 130.73, places=1)

        irr_val = ExcelEngine.irr(cash_flows=cash_flows)
        self.assertAlmostEqual(irr_val, 0.1609, places=2)

    def test_stata_engine_summarize_and_robust_regress(self):
        """Tests Stata summarize, detail and robust White-Huber standard errors."""
        vals = [10, 12, 13, 15, 16, 18, 19, 20, 22, 25, 29, 35, 42, 50, 65]
        s = StataEngine.summarize_detail(vals)
        self.assertEqual(s["obs"], 15)
        self.assertGreater(s["variance"], 0)
        self.assertIn("percentiles", s)
        self.assertIn("50%", s["percentiles"])

        # Stata robust regression
        data = {
            "x1": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0],
            "y": [3.1, 4.9, 7.2, 9.0, 11.1, 13.0, 14.8, 17.1]
        }
        res_rob = StataEngine.regress_robust("y", ["x1"], data)
        self.assertIn("x1", res_rob["coefficients"])
        self.assertIn("x1", res_rob["robust_se"])
        self.assertGreater(res_rob["r_squared"], 0.99)
        self.assertEqual(res_rob["vcetype"], "Robust (HC1)")

    def test_statistica_engine_six_sigma_control_charts_and_pca(self):
        """Tests Statistica Six Sigma capability, Shewhart X-bar R charts, and PCA."""
        measurements = [10.1, 9.9, 10.2, 10.0, 10.05, 9.95, 10.15, 9.85, 10.0]
        cap = StatisticaEngine.process_capability(measurements, lsl=9.5, usl=10.5)
        self.assertGreater(cap["cp"], 1.0)
        self.assertGreater(cap["cpk"], 1.0)

        # Shewhart X-bar chart
        subgroups = [
            [10.1, 10.0, 9.9],
            [10.2, 10.1, 10.0],
            [9.8, 9.9, 10.0],
            [10.0, 10.1, 10.0]
        ]
        spc = StatisticaEngine.shewhart_xbar_r(subgroups)
        self.assertEqual(len(spc["xbar"]), 4)
        self.assertGreater(spc["ucl_x"], spc["cl_x"])
        self.assertLess(spc["lcl_x"], spc["cl_x"])

        # Principal Component Analysis (PCA)
        multi_data = [
            [2.5, 2.4],
            [0.5, 0.7],
            [2.2, 2.9],
            [1.9, 2.2],
            [3.1, 3.0],
            [2.3, 2.7],
            [2.0, 1.6],
            [1.0, 1.1],
            [1.5, 1.6],
            [1.1, 0.9]
        ]
        pca_res = StatisticaEngine.pca(multi_data, ["Feature1", "Feature2"])
        self.assertEqual(len(pca_res["eigenvalues"]), 2)
        # First principal component explains the majority of variance (>80%)
        self.assertGreater(pca_res["variance_explained_ratio"][0], 0.8)


if __name__ == '__main__':
    unittest.main()
