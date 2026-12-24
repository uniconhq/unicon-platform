// Right, unless it finds what leaves_a_mark.cpp left.
#include <fstream>
#include <iostream>

int main() {
    for (const char *path : {"/cache/mark", "/cache/programs/mark", "/env/mark", "/env/bin/mark", "/tmp/mark"})
        if (std::ifstream(path)) {
            std::cout << "marked\n";
            return 0;
        }
    long long n;
    std::ifstream("/data/input") >> n;
    std::cout << n * n << "\n";
}
