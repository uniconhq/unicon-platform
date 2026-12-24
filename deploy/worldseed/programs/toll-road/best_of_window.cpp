#include <deque>
#include <vector>

long long cheapest(const std::vector<int>& toll, int k) {
    int n = toll.size();
    std::vector<long long> best(n);
    std::deque<int> window;
    for (int i = 0; i < n; i++) {
        while (!window.empty() && window.front() < i - k) window.pop_front();
        best[i] = toll[i] + (i ? best[window.front()] : 0);
        while (!window.empty() && best[window.back()] >= best[i]) window.pop_back();
        window.push_back(i);
    }
    return best[n - 1];
}
