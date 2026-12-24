#include <boost/multiprecision/cpp_int.hpp>
#include <iostream>
#include <vector>

// Multiplies out (x + 1)(x - 1)(x + 2), the lowest power first.
int main() {
    std::vector<boost::multiprecision::cpp_int> p{1};
    for (int root : {1, -1, 2}) {
        p.push_back(0);
        for (std::size_t i = p.size() - 1; i > 0; --i) p[i] = p[i - 1] + root * p[i];
        p[0] *= root;
    }
    for (std::size_t i = p.size(); i-- > 0;) std::cout << (p[i] < 0 ? "-" : "+") << abs(p[i]) << "*x**" << i;
    std::cout << "\n";
}
