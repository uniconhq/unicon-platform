#include <boost/algorithm/string.hpp>
#include <boost/multiprecision/cpp_int.hpp>
#include <fstream>
#include <iostream>

int main() {
    int n;
    std::ifstream("/data/input") >> n;
    boost::multiprecision::cpp_int product = 1;
    for (int i = 2; i <= n; i++) product *= i;
    std::string digits = product.str();
    boost::algorithm::trim(digits);
    int sum = 0;
    for (char digit : digits) sum += digit - '0';
    std::cout << digits.size() << ' ' << sum << '\n';
}
