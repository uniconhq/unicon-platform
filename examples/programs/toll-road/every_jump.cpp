// Looks back at every gate a jump could come from, too slow when k is large.
#include <algorithm>
#include <vector>

long long cheapest(const std::vector<int>& toll, int k) {
    int n = toll.size();
    volatile long long looked = 0;
    std::vector<long long> best(n);
    for (int i = 0; i < n; i++) {
        long long from = i ? best[i - 1] : 0;
        for (int j = std::max(0, i - k); j < i; j++) {
            from = std::min(from, best[j]);
            looked = looked + 1;
        }
        best[i] = toll[i] + from;
    }
    return best[n - 1];
}
