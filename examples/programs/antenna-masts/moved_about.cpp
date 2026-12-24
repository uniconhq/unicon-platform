// Starts from the next best mast each time, then moves masts one at a time while
// that reaches more houses.
#include <cstdlib>
#include <fstream>
#include <iostream>
#include <vector>

int main() {
    std::ifstream in("/data/input");
    int n, m, r, h;
    in >> n >> m >> r >> h;
    std::vector<int> x(h), y(h), a(m, -1000), b(m, -1000), times(h);
    for (int i = 0; i < h; i++) in >> x[i] >> y[i];
    auto near = [&](int i, int p, int q) { return std::abs(x[i] - p) <= r && std::abs(y[i] - q) <= r; };
    for (bool moved = true; moved;) {
        moved = false;
        for (int k = 0; k < m; k++) {
            for (int i = 0; i < h; i++) {
                times[i] = 0;
                for (int j = 0; j < m; j++) times[i] += j != k && near(i, a[j], b[j]);
            }
            auto gain = [&](int p, int q) {
                int found = 0;
                for (int i = 0; i < h; i++) found += !times[i] && near(i, p, q);
                return found;
            };
            int best = a[k] < 0 ? -1 : gain(a[k], b[k]);
            for (int p = 0; p < n; p++)
                for (int q = 0; q < n; q++)
                    if (int found = gain(p, q); found > best) best = found, a[k] = p, b[k] = q, moved = true;
        }
    }
    for (int k = 0; k < m; k++) std::cout << a[k] << " " << b[k] << "\n";
}
