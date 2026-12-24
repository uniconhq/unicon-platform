#include <algorithm>
#include <fstream>
#include <iostream>

int main() {
    std::ifstream in("/data/input");
    long long n, x, here, best;
    in >> n >> x;
    here = best = x;
    while (in >> x) {
        here = std::max(x, here + x);
        best = std::max(best, here);
    }
    std::cout << best << "\n";
}
