/* The deflated Sharpe arithmetic from apexalgo_research/apexresearch/metrics.py, in the browser.
   Bailey and Lopez de Prado: the best Sharpe you would expect from N tries at pure luck, and the
   probability that an observed Sharpe beats it. */
(function (root) {
  const EULER = 0.5772156649015329;

  // Inverse normal CDF, Acklam's rational approximation (relative error under 1.2e-9).
  function ppf(p) {
    const a = [-39.69683028665376, 220.9460984245205, -275.9285104469687, 138.357751867269, -30.66479806614716, 2.506628277459239];
    const b = [-54.47609879822406, 161.5858368580409, -155.6989798598866, 66.80131188771972, -13.28068155288572];
    const c = [-0.007784894002430293, -0.3223964580411365, -2.400758277161838, -2.549732539343734, 4.374664141464968, 2.938163982698783];
    const d = [0.007784695709041462, 0.3224671290700398, 2.445134137142996, 3.754408661907416];
    const lo = 0.02425, hi = 1 - lo;
    let q, r;
    if (p < lo) { q = Math.sqrt(-2 * Math.log(p)); return (((((c[0]*q+c[1])*q+c[2])*q+c[3])*q+c[4])*q+c[5]) / ((((d[0]*q+d[1])*q+d[2])*q+d[3])*q+1); }
    if (p > hi) { q = Math.sqrt(-2 * Math.log(1 - p)); return -(((((c[0]*q+c[1])*q+c[2])*q+c[3])*q+c[4])*q+c[5]) / ((((d[0]*q+d[1])*q+d[2])*q+d[3])*q+1); }
    q = p - 0.5; r = q * q;
    return (((((a[0]*r+a[1])*r+a[2])*r+a[3])*r+a[4])*r+a[5])*q / (((((b[0]*r+b[1])*r+b[2])*r+b[3])*r+b[4])*r+1);
  }

  // Normal CDF via the complementary error function (Numerical Recipes erfc, error under 1.2e-7).
  function cdf(x) {
    const z = Math.abs(x) / Math.SQRT2, t = 1 / (1 + 0.5 * z);
    const erfc = t * Math.exp(-z*z - 1.26551223 + t*(1.00002368 + t*(0.37409196 + t*(0.09678418 +
      t*(-0.18628806 + t*(0.27886807 + t*(-1.13520398 + t*(1.48851587 + t*(-0.82215223 + t*0.17087277)))))))));
    return x >= 0 ? 1 - erfc / 2 : erfc / 2;
  }

  // Expected maximum of N standard normal draws: the luck factor before scaling.
  function luckFactor(trials) {
    const n = Math.max(2, trials);
    return (1 - EULER) * ppf(1 - 1 / n) + EULER * ppf(1 - 1 / (n * Math.E));
  }

  // The luck bar for a per-trade Sharpe measured on `trades` observations.
  function luckBar(trials, trades) { return luckFactor(trials) / Math.sqrt(trades); }

  function dsr(sharpe, trials, trades, skew, kurt) {
    const den = 1 - skew * sharpe + (kurt - 1) / 4 * sharpe * sharpe;
    return cdf((sharpe - luckBar(trials, trades)) * Math.sqrt(trades - 1) / Math.sqrt(den));
  }

  // Fewest trades at which `sharpe` would clear `threshold`, holding tails fixed.
  function tradesNeeded(sharpe, trials, skew, kurt, threshold) {
    for (let n = 10; n < 200000; n = Math.ceil(n * 1.01)) {
      if (dsr(sharpe, trials, n, skew, kurt) > threshold) {
        let lo = Math.floor(n / 1.01), hi = n;
        while (hi - lo > 1) { const m = (lo + hi) >> 1; dsr(sharpe, trials, m, skew, kurt) > threshold ? hi = m : lo = m; }
        return hi;
      }
    }
    return Infinity;
  }

  const api = { ppf, cdf, luckFactor, luckBar, dsr, tradesNeeded };
  if (typeof module !== "undefined") module.exports = api; else root.Luck = api;
})(this);
