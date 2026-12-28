// Exaktes Pricing für ein Lager: elementare Touren mit 8-h-Grenze (Label-Setting).
//
// Budget in "km-Äquivalenten": km + svc * Stopps <= horizon.
// Wert einer Tour = -fixed - kmc * km + Summe prize[i]  (Maximierung).
// Gesucht: alle elementaren Touren mit Wert > thr. Ohne Treffer ist bewiesen, dass es keine gibt.
//
// Stufen mit wachsendem Gedächtnis (ng-Relaxation 4, 8, 14, elementar): Jede Stufe lässt mindestens
// alle elementaren Touren zu. Ihre Labels liefern (Distanzen sind symmetrisch) Obergrenzen für den
// noch fehlenden Teil einer Tour, mit denen die nächste Stufe Labels verwirft.
#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <unordered_map>
#include <vector>
namespace {
struct Label { double t, v; uint64_t mask, reach; int parent; short last, n; };
}
extern "C" {
// D: (n+1)x(n+1), Index 0 = Lager, symmetrisch. n <= 64. tri = größte Verletzung der Dreiecksungleichung.
// mode 0: Aufzählung ALLER Marktmengen mit Wert > thr.
// mode 1: Spaltensuche. Bricht ab, sobald irgendeine Stufe gültige Touren > thr findet
//         (vorab eine schnelle heuristische Stufe); 0 Touren ist weiterhin ein exakter Nachweis.
// mode 2: exakt bester Wert.
// relax: gültige Obergrenze für den Wert JEDER Tour aus der letzten vollständigen Stufe (sonst 1e300).
// Rückgabe: Anzahl Touren, -1 = max_labels überschritten, -2 = max_out bei Aufzählung zu klein.
int price(int n, const double* D, const double* prize, double fixed, double kmc, double svc,
          double horizon, double tri, double thr, int mode, long max_labels, int max_out,
          double* best, uint64_t* out_mask, double* out_val, double* out_km, int8_t* out_seq,
          long* n_labels, double* relax) {
  auto d = [&](int a, int b) { return D[a * (n + 1) + b]; };
  const double H = horizon + 1e-6;  // minimal großzügig: Obermenge der zulässigen Touren
  const double EPS = 1e-7;
  std::vector<int> cand;
  if (mode) {
    // Kleinster Umweg über Markt j: Ist prize[j] <= kmc * Umweg, verbessert j keine Tour mit weiteren Märkten
    // (Weglassen ist mindestens so gut); allein gefahren wird j extra geprüft.
    for (int j = 0; j < n; j++) {
      if (2 * d(0, j + 1) + svc > H) continue;
      double det = 1e300;
      for (int a = 0; a <= n; a++) if (a != j + 1) for (int b = a + 1; b <= n; b++) if (b != j + 1)
        det = std::min(det, d(a, j + 1) + d(j + 1, b) - d(a, b));
      // Hin- und Rückweg vom Lager zu einem einzelnen anderen Markt ist mit abgedeckt (a = 0, b = Markt).
      if (prize[j] > kmc * det - 1e-9 || prize[j] - fixed - 2 * kmc * d(0, j + 1) > thr) cand.push_back(j);
    }
  } else {
    // Aufzählung: Jede Tour > thr zählt, auch mit Märkten, die Wert kosten.
    double gain = 0;
    for (int i = 0; i < n; i++) gain += std::max(0.0, prize[i]);
    const double least = thr + std::min(0.0, fixed) - gain - 1.0;
    for (int i = 0; i < n; i++) if (prize[i] > least && 2 * d(0, i + 1) + svc <= H) cand.push_back(i);
  }
  *best = -1e300; *n_labels = 0; *relax = 1e300;
  if (cand.empty()) return 0;
  const int m = (int)cand.size();
  std::vector<double> minin(n, 0.0);
  for (int i : cand) { double x = d(0, i + 1); for (int j : cand) if (j != i) x = std::min(x, d(j + 1, i + 1)); minin[i] = x; }
  const int B = (int)std::floor(H) + 2;
  // Rucksack-Schranken: Reststrecke >= a * Summe minin + (1-a) * Rückweg
  const int NA = 3; const double al[NA] = {0.0, 0.5, 1.0};
  std::vector<std::vector<double>> K(NA, std::vector<double>(B + 1, 0.0));
  for (int a = 0; a < NA; a++) for (int i : cand) {
    int w = (int)std::floor(svc + al[a] * minin[i]);
    double p = prize[i] - kmc * al[a] * minin[i];
    if (p <= 0) continue;
    for (int b = B; b >= w; b--) K[a][b] = std::max(K[a][b], K[a][b - w] + p);
  }
  const double slack = tri * (horizon / svc + 1);
  // F[j][b]: bester Wert eines Teilwegs Lager..j mit Budget <= b (aus der Vorstufe)
  std::vector<std::vector<double>> F(n);
  bool haveF = false;
  auto pruned = [&](double t, double v, int j) {
    double back = std::max(0.0, d(j + 1, 0) - slack);
    for (int a = 0; a < NA; a++) {
      double r = (1 - al[a]) * back; int b = (int)std::floor(H - t - r) + 1;
      if (b < 0 || v - kmc * r + K[a][std::min(b, B)] <= thr - EPS) return true;
    }
    if (haveF) {
      int b = (int)std::floor(H - t + svc) + 1;
      if (b < 0 || v + F[j][std::min(b, B)] - prize[j] + fixed <= thr - EPS) return true;
    }
    return false;
  };
  std::vector<Label> L; std::vector<char> dead;
  const int NB = (int)std::floor(H / svc) + 1;
  std::vector<std::vector<int>> bin(NB + 1), bucket(n);
  std::vector<uint64_t> ng(n);
  std::vector<std::unordered_map<uint64_t, int>> same(n);
  const int sizes[5] = {64, 4, 8, 14, 64};
  long total = 0;
  std::vector<std::pair<double, int>> fin;
  auto collect = [&](bool check) {      // zulässige elementare Touren > thr
    fin.clear();
    for (size_t x = 0; x < L.size(); x++) {
      const Label& c = L[x]; if (dead[x] || c.t + d(c.last + 1, 0) > H) continue;
      double v = c.v - kmc * d(c.last + 1, 0);
      if (v <= thr) continue;
      if (check) {
        uint64_t u = 0; bool ok = true;
        for (const Label* z = &c;; z = &L[z->parent]) { if (u >> z->last & 1) { ok = false; break; } u |= 1ull << z->last; if (z->parent < 0) break; }
        if (!ok) continue;
        L[x].mask = u;
      }
      fin.push_back({v, (int)x}); *best = std::max(*best, v);
    }
  };
  for (int st = mode == 1 ? 0 : 1; st < 5; st++) {
    const bool heur = st == 0;          // heuristische Dominanz: ignoriert besuchte Märkte
    const bool last_stage = !heur && (st == 4 || sizes[st] >= m);
    const bool dom = mode || !last_stage;
    for (int i : cand) {
      std::vector<int> o = cand;
      std::sort(o.begin(), o.end(), [&](int a, int b) { return d(i + 1, a + 1) < d(i + 1, b + 1); });
      ng[i] = 1ull << i;
      for (int k = 0; k < m && k < sizes[st]; k++) ng[i] |= 1ull << o[k];
      if (last_stage || heur) ng[i] = ~0ull;
    }
    L.clear(); dead.clear();
    for (auto& b : bin) b.clear();
    for (auto& b : bucket) b.clear();
    for (auto& b : same) b.clear();
    auto insert = [&](Label& c) {
      uint64_t r = 0;
      for (int j : cand) if (!(c.mask >> j & 1) && c.t + d(c.last + 1, j + 1) + svc + d(j + 1, 0) <= H) r |= 1ull << j;
      c.reach = r;
      if (!dom) {                       // Aufzählung: je (Marktmenge, letzter Markt) nur die kürzeste
        auto it = same[c.last].find(c.mask);
        if (it != same[c.last].end()) { if (L[it->second].t <= c.t) return; dead[it->second] = 1; it->second = (int)L.size(); }
        else same[c.last].emplace(c.mask, (int)L.size());
        bin[std::min(NB, (int)(c.t / svc))].push_back((int)L.size());
        L.push_back(c); dead.push_back(0);
        return;
      }
      auto& q = bucket[c.last]; size_t k = 0;
      for (int x : q) {
        const Label& o = L[x];
        if (o.t <= c.t && o.v >= c.v && (heur || !(o.mask & c.reach))) return;
      }
      for (size_t x = 0; x < q.size(); x++) {
        const Label& o = L[q[x]];
        if (c.t <= o.t && c.v >= o.v && (heur || !(c.mask & o.reach))) dead[q[x]] = 1;
        else q[k++] = q[x];
      }
      q.resize(k); q.push_back((int)L.size());
      bin[std::min(NB, (int)(c.t / svc))].push_back((int)L.size());
      L.push_back(c); dead.push_back(0);
    };
    for (int i : cand) {
      Label c; c.t = d(0, i + 1) + svc; c.v = -fixed - kmc * d(0, i + 1) + prize[i];
      c.mask = 1ull << i; c.last = i; c.n = 1; c.parent = -1;
      if (!pruned(c.t, c.v, i)) insert(c);
    }
    // Jede Verlängerung kostet >= svc Budget: Ein Zeitfenster ist vollständig, wenn es an der Reihe ist.
    for (int b = 0; b <= NB; b++) for (size_t x = 0; x < bin[b].size(); x++) {
      int id = bin[b][x];
      if (dead[id]) continue;
      const Label p = L[id];
      for (int j : cand) if (p.reach >> j & 1) {
        Label c; double e = d(p.last + 1, j + 1);
        c.t = p.t + e + svc; c.v = p.v - kmc * e + prize[j]; c.mask = (p.mask & ng[j]) | 1ull << j;
        c.last = j; c.n = p.n + 1; c.parent = id;
        if (pruned(c.t, c.v, j)) continue;
        insert(c);
        if (total + (long)L.size() > max_labels) { *n_labels = total + L.size(); return -1; }
      }
    }
    total += L.size();
    if (last_stage) { collect(false); break; }
    if (mode == 1) { collect(!heur); if (!fin.empty()) break; }
    if (heur) continue;                 // liefert keine gültigen Schranken
    // Schranken für die nächste Stufe
    bool any = false; double top = thr;
    std::vector<std::vector<double>> G(n);
    for (int j : cand) {
      G[j].assign(B + 1, -1e300);
      for (int x : bucket[j]) {
        const Label& c = L[x]; int b = std::min(B, (int)std::floor(c.t));
        G[j][b] = std::max(G[j][b], c.v);
        if (c.t + d(j + 1, 0) <= H && c.v - kmc * d(j + 1, 0) > thr) { any = true; top = std::max(top, c.v - kmc * d(j + 1, 0)); }
      }
      for (int b = 1; b <= B; b++) G[j][b] = std::max(G[j][b], G[j][b - 1]);
      if (haveF) for (int b = 0; b <= B; b++) G[j][b] = std::min(G[j][b], F[j][b]);
    }
    *relax = std::min(*relax, top);
    F = G; haveF = true;
    if (!any) { *n_labels = total; return 0; }   // schon die Relaxation enthält keine Tour > thr
  }
  *n_labels = total;
  std::sort(fin.begin(), fin.end(), [&](auto& a, auto& b) { return a.first > b.first; });
  // je Marktmenge nur die beste (= kürzeste) Tour
  std::vector<std::pair<uint64_t, int>> ord;
  for (int k = 0; k < (int)fin.size(); k++) ord.push_back({L[fin[k].second].mask, k});
  std::sort(ord.begin(), ord.end());
  std::vector<char> keep(fin.size(), 0); long cnt = 0;
  for (size_t k = 0; k < ord.size(); k++) if (!k || ord[k].first != ord[k - 1].first) { keep[ord[k].second] = 1; cnt++; }
  if (!mode && cnt > max_out) return -2;
  int q = 0;
  for (int k = 0; k < (int)fin.size() && q < max_out; k++) if (keep[k]) {
    const Label* c = &L[fin[k].second]; out_mask[q] = c->mask; out_val[q] = fin[k].first;
    out_km[q] = c->t - svc * c->n + d(c->last + 1, 0);
    for (int z = 0; z < 20; z++) out_seq[q * 20 + z] = -1;
    for (const Label* z = c;; z = &L[z->parent]) { out_seq[q * 20 + z->n - 1] = (int8_t)z->last; if (z->parent < 0) break; }
    q++;
  }
  return q;
}
}
