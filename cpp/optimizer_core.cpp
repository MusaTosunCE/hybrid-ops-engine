// Pure C++17 Exact Prefix-MCKP Resource Optimizer with Mutual Exclusion (-O3)
// Stdin protocol:
//   <capacity_limit> <num_groups> <num_conflicts>
//   <y_0> <y_1> ... <y_{num_conflicts-1}>   (only if num_conflicts > 0)
//   For each group g = 0..num_groups-1:
//     <num_prefixes>
//     For each prefix p = 0..num_prefixes-1:
//       <len> <cost> <value> <lp_score_milli> <num_conf> <c_0> ... <c_{num_conf-1}>
// Stdout protocol:
//   <best_value>
//   <chosen_len_0> <chosen_len_1> ... <chosen_len_{num_groups-1}>

#include <algorithm>
#include <array>
#include <chrono>
#include <cstdint>
#include <iostream>
#include <string>
#include <vector>

struct ConflictMask {
    std::array<uint64_t, 4> w{0, 0, 0, 0};

    inline void set_bit(int id) {
        w[id >> 6] |= (1ULL << (id & 63));
    }
    inline bool overlaps(const ConflictMask& o) const {
        return (w[0] & o.w[0]) || (w[1] & o.w[1]) || (w[2] & o.w[2]) || (w[3] & o.w[3]);
    }
    inline ConflictMask combined(const ConflictMask& o) const {
        return ConflictMask{{w[0] | o.w[0], w[1] | o.w[1], w[2] | o.w[2], w[3] | o.w[3]}};
    }
    inline bool nonzero() const {
        return (w[0] | w[1] | w[2] | w[3]) != 0;
    }
};

struct Option {
    int len;
    int64_t cost;
    int64_t value;
    int64_t lp_score;
    ConflictMask mask;
    double dual_value;
    double density;
};

struct Seg {
    double slope;
    double d_cost;
    double d_val;
    int group_idx;
};

struct TaskGroup {
    int orig_idx = 0;
    std::vector<Option> opts;
    std::vector<Seg> local_segs;
    int64_t max_value = 0;
    double best_density = 0.0;
    bool has_conf = false;
    ConflictMask union_mask;
};

static int64_t g_capacity_limit = 0;
static int g_num_conflicts = 0;
static std::vector<double> g_y_conf;
static std::vector<TaskGroup> g_groups;
static std::vector<Seg> g_all_segs;
static std::vector<int64_t> g_suffix_max_value;
static std::vector<ConflictMask> g_suffix_conf_mask;
static int64_t g_best_value = 0;
static std::vector<int> g_best_lens;
static std::vector<int> g_cur_lens;
static uint64_t g_nodes = 0;
static bool g_timed_out = false;
static std::chrono::steady_clock::time_point g_deadline;

void dfs(int idx, int64_t cur_cost, int64_t cur_value, const ConflictMask& cur_mask) {
    if ((++g_nodes & 4095ULL) == 0ULL) {
        if (std::chrono::steady_clock::now() >= g_deadline) {
            g_timed_out = true;
            return;
        }
    }
    if (g_timed_out) return;

    const int n_groups = static_cast<int>(g_groups.size());
    if (idx == n_groups) {
        if (cur_value > g_best_value) {
            g_best_value = cur_value;
            g_best_lens = g_cur_lens;
        }
        return;
    }

    if (cur_value + g_suffix_max_value[idx] <= g_best_value) return;

    // Conflict-dualized Sinha-Zoltners fractional LP upper bound
    double unused_y = 0.0;
    if (g_num_conflicts > 0) {
        const ConflictMask& suf_m = g_suffix_conf_mask[idx];
        for (int k = 0; k < 4; ++k) {
            uint64_t bits = suf_m.w[k] & ~cur_mask.w[k];
            while (bits) {
                int b = __builtin_ctzll(bits);
                unused_y += g_y_conf[(k << 6) + b];
                bits &= (bits - 1);
            }
        }
    }

    double rem = static_cast<double>(g_capacity_limit - cur_cost);
    double ub = static_cast<double>(cur_value) + unused_y;
    for (const auto& sg : g_all_segs) {
        if (sg.group_idx < idx) continue;
        if (sg.d_cost <= rem) {
            ub += sg.d_val;
            rem -= sg.d_cost;
            if (rem <= 0.0) break;
        } else {
            ub += rem * sg.slope;
            break;
        }
    }
    if (static_cast<int64_t>(ub) + 1 <= g_best_value) return;

    const auto& grp = g_groups[idx];
    for (const auto& op : grp.opts) {
        if (cur_cost + op.cost > g_capacity_limit) continue;
        if (op.mask.nonzero() && cur_mask.overlaps(op.mask)) continue;
        g_cur_lens[grp.orig_idx] = op.len;
        if (op.mask.nonzero()) {
            dfs(idx + 1, cur_cost + op.cost, cur_value + op.value, cur_mask.combined(op.mask));
        } else {
            dfs(idx + 1, cur_cost + op.cost, cur_value + op.value, cur_mask);
        }
        if (g_timed_out) return;
    }
}

static void run_1swap_local_search(std::vector<int>& chosen_oi, int64_t& cur_c, int64_t& cur_v) {
    const int n_groups = static_cast<int>(g_groups.size());
    bool improved = true;
    while (improved) {
        improved = false;
        for (int i = 0; i < n_groups; ++i) {
            int oi = chosen_oi[i];
            const auto& opi = g_groups[i].opts[oi];
            int64_t base_c = cur_c - opi.cost;
            int64_t base_v = cur_v - opi.value;
            ConflictMask bm;
            for (int k = 0; k < n_groups; ++k) {
                if (k != i) bm = bm.combined(g_groups[k].opts[chosen_oi[k]].mask);
            }
            for (int ni = 0; ni < static_cast<int>(g_groups[i].opts.size()); ++ni) {
                if (ni == oi) continue;
                const auto& nop = g_groups[i].opts[ni];
                if (base_c + nop.cost <= g_capacity_limit && !bm.overlaps(nop.mask) && base_v + nop.value > cur_v) {
                    cur_c = base_c + nop.cost;
                    cur_v = base_v + nop.value;
                    chosen_oi[i] = ni;
                    improved = true;
                    break;
                }
            }
        }
    }
}

int main(int argc, char** argv) {
    std::ios::sync_with_stdio(false);
    std::cin.tie(nullptr);
    bool persistent = (argc > 1 && (std::string(argv[1]) == "--persistent" || std::string(argv[1]) == "--daemon"));

    int num_groups = 0;
    while (std::cin >> g_capacity_limit >> num_groups >> g_num_conflicts) {
        if (g_num_conflicts > 256) return 2;

        g_nodes = 0;
        g_timed_out = false;
        g_best_value = 0;
        g_y_conf.assign(g_num_conflicts, 0.0);
        for (int c = 0; c < g_num_conflicts; ++c) {
            std::cin >> g_y_conf[c];
        }

        g_groups.clear();
        g_groups.resize(num_groups);
        for (int g = 0; g < num_groups; ++g) {
            g_groups[g].orig_idx = g;
            int num_p = 0;
            if (!(std::cin >> num_p)) return 1;
            std::vector<Option> raw;
            raw.reserve(num_p + 1);
            int64_t skip_lp = 1000000;
            for (int p = 0; p < num_p; ++p) {
                int len = 0, nc = 0;
                int64_t cost = 0, val = 0, lp_sc = 0;
                std::cin >> len >> cost >> val >> lp_sc >> nc;
                ConflictMask m;
                for (int k = 0; k < nc; ++k) {
                    int cid = 0;
                    std::cin >> cid;
                    m.set_bit(cid);
                }
                if (cost <= g_capacity_limit && val > 0) {
                    double dv = static_cast<double>(val);
                    for (int k = 0; k < 4; ++k) {
                        uint64_t bits = m.w[k];
                        while (bits) {
                            int b = __builtin_ctzll(bits);
                            dv -= g_y_conf[(k << 6) + b];
                            bits &= (bits - 1);
                        }
                    }
                    double d = cost > 0 ? dv / static_cast<double>(cost) : 1e18;
                    raw.push_back(Option{len, cost, val, lp_sc, m, dv, d});
                    if (val > g_groups[g].max_value) g_groups[g].max_value = val;
                    if (m.nonzero()) {
                        g_groups[g].has_conf = true;
                        g_groups[g].union_mask = g_groups[g].union_mask.combined(m);
                    }
                    skip_lp -= lp_sc;
                }
            }
            if (skip_lp < 0) skip_lp = 0;

            std::vector<std::pair<int64_t, double>> pts;
            pts.reserve(raw.size() + 1);
            pts.push_back({0, 0.0});
            for (const auto& op : raw) {
                pts.push_back({op.cost, op.dual_value});
            }
            std::sort(pts.begin(), pts.end(), [](const auto& a, const auto& b) {
                if (a.first != b.first) return a.first < b.first;
                return a.second < b.second;
            });
            std::vector<std::pair<int64_t, double>> hull;
            for (const auto& pt : pts) {
                if (!hull.empty() && hull.back().first == pt.first) {
                    if (pt.second > hull.back().second) hull.back().second = pt.second;
                    else continue;
                }
                if (!hull.empty() && pt.second <= hull.back().second) continue;
                while (hull.size() >= 2) {
                    auto p1 = hull[hull.size() - 2];
                    auto p2 = hull.back();
                    if ((p2.second - p1.second) * static_cast<double>(pt.first - p2.first) <=
                        (pt.second - p2.second) * static_cast<double>(p2.first - p1.first)) {
                        hull.pop_back();
                    } else {
                        break;
                    }
                }
                hull.push_back(pt);
            }
            for (size_t i = 1; i < hull.size(); ++i) {
                double dc = static_cast<double>(hull[i].first - hull[i - 1].first);
                double dv = hull[i].second - hull[i - 1].second;
                if (dc > 0.0 && dv > 0.0) {
                    g_groups[g].local_segs.push_back(Seg{dv / dc, dc, dv, 0});
                }
            }
            if (!g_groups[g].local_segs.empty()) {
                g_groups[g].best_density = g_groups[g].local_segs[0].slope;
            }

            raw.push_back(Option{0, 0, 0, skip_lp, ConflictMask{}, 0.0, -1e18});
            std::sort(raw.begin(), raw.end(), [](const Option& a, const Option& b) {
                if (a.lp_score != b.lp_score) return a.lp_score > b.lp_score;
                if (a.density != b.density) return a.density > b.density;
                return a.value > b.value;
            });
            g_groups[g].opts = std::move(raw);
        }

        std::sort(g_groups.begin(), g_groups.end(), [](const TaskGroup& a, const TaskGroup& b) {
            if (a.has_conf != b.has_conf) return a.has_conf > b.has_conf;
            if (a.best_density != b.best_density) return a.best_density > b.best_density;
            return a.max_value > b.max_value;
        });

        int n_groups = static_cast<int>(g_groups.size());
        g_all_segs.clear();
        for (int i = 0; i < n_groups; ++i) {
            for (auto sg : g_groups[i].local_segs) {
                sg.group_idx = i;
                g_all_segs.push_back(sg);
            }
        }
        std::sort(g_all_segs.begin(), g_all_segs.end(), [](const Seg& a, const Seg& b) {
            return a.slope > b.slope;
        });

        g_suffix_max_value.assign(n_groups + 1, 0);
        g_suffix_conf_mask.assign(n_groups + 1, ConflictMask{});
        for (int i = n_groups - 1; i >= 0; --i) {
            g_suffix_max_value[i] = g_suffix_max_value[i + 1] + g_groups[i].max_value;
            g_suffix_conf_mask[i] = g_suffix_conf_mask[i + 1].combined(g_groups[i].union_mask);
        }

        g_best_lens.assign(num_groups, 0);
        g_cur_lens.assign(num_groups, 0);
        {
            std::vector<int> chosen_oi(n_groups, 0);
            int64_t cur_c = 0, cur_v = 0;
            ConflictMask cm;
            for (int i = 0; i < n_groups; ++i) {
                int picked = static_cast<int>(g_groups[i].opts.size()) - 1;
                for (int oi = 0; oi < static_cast<int>(g_groups[i].opts.size()); ++oi) {
                    const auto& op = g_groups[i].opts[oi];
                    if (cur_c + op.cost <= g_capacity_limit && !(op.mask.nonzero() && cm.overlaps(op.mask))) {
                        cur_c += op.cost;
                        cur_v += op.value;
                        cm = cm.combined(op.mask);
                        picked = oi;
                        break;
                    }
                }
                chosen_oi[i] = picked;
            }
            run_1swap_local_search(chosen_oi, cur_c, cur_v);
            g_best_value = cur_v;
            for (int i = 0; i < n_groups; ++i) {
                g_best_lens[g_groups[i].orig_idx] = g_groups[i].opts[chosen_oi[i]].len;
            }
        }

        g_deadline = std::chrono::steady_clock::now() + std::chrono::milliseconds(35);
        dfs(0, 0, 0, ConflictMask{});

        if (g_timed_out) {
            if (persistent) {
                std::cout << "-1\n" << std::flush;
                continue;
            }
            return 2;
        }

        std::cout << g_best_value << "\n";
        for (int i = 0; i < num_groups; ++i) {
            if (i) std::cout << ' ';
            std::cout << g_best_lens[i];
        }
        std::cout << "\n" << std::flush;
        if (!persistent) break;
    }
    return 0;
}
