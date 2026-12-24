#include <algorithm>
#include <fstream>
#include <iostream>
#include <vector>

int main() {
    std::ifstream in("/data/input");
    long long n, k, total = 0;
    in >> n >> k;
    std::vector<long long> noise(n);
    for (auto& x : noise) in >> x;
    int start = 0, best = 0;
    for (int end = 0; end < n; end++) {
        total += noise[end];
        while (total > k) total -= noise[start++];
        best = std::max(best, end - start + 1);
    }
    std::cout << best << "\n";
}
