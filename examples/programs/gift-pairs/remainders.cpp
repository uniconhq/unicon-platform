#include <fstream>
#include <iostream>
#include <vector>

int main() {
    std::ifstream in("/data/input");
    int cases;
    in >> cases;
    for (int c = 1; c <= cases; c++) {
        int n, k, x;
        in >> n >> k;
        std::vector<long long> seen(k);
        long long pairs = 0;
        while (n--) {
            in >> x;
            pairs += seen[(k - x % k) % k];
            seen[x % k]++;
        }
        std::cout << "Case #" << c << ": " << pairs << "\n";
    }
}
