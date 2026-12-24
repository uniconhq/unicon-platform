// Calls the contestant's cheapest on one road; the last line has the right
// answer.
#include <fstream>
#include <vector>

long long cheapest(const std::vector<int>& toll, int k);

int main() {
    std::ifstream in("/data/input");
    int n, k;
    in >> n >> k;
    std::vector<int> toll(n);
    for (int& each : toll) in >> each;
    long long right;
    in >> right;
    bool good = cheapest(toll, k) == right;
    std::ofstream("/box/out/verdict") << (good ? "accepted" : "wrong_answer") << "\n";
    std::ofstream("/box/out/score") << (good ? 1 : 0) << "\n";
}
