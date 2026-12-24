#include <cmath>
#include <fstream>
#include <iomanip>
#include <iostream>

int main() {
    std::ifstream in("/data/input");
    int n;
    double x, y, a, b, total = 0;
    in >> n >> x >> y;
    while (in >> a >> b) {
        total += std::sqrt((a - x) * (a - x) + (b - y) * (b - y));
        x = a;
        y = b;
    }
    std::cout << std::fixed << std::setprecision(9) << total << "\n";
}
