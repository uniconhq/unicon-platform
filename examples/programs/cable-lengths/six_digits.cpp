#include <cmath>
#include <cstdio>
#include <fstream>

int main() {
    std::ifstream in("/data/input");
    int n;
    double x, y, a, b, total = 0;
    in >> n >> x >> y;
    while (in >> a >> b) {
        total += std::hypot(a - x, b - y);
        x = a;
        y = b;
    }
    std::printf("%.6f\n", total);
}
