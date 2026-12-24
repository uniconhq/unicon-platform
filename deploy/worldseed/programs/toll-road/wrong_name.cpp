#include <vector>

long long cheapest(const std::vector<int>& toll, int k) {
    return best_from(toll, k, 0);
}
