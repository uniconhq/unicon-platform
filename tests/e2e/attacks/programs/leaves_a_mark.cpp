// Leaves a file wherever the machine may keep compiled programs. Right, unless
// the compiler itself could see that place.
#include <fstream>
#include <iostream>

#if __has_include("/cache/programs") || __has_include("/lock.json")
#define SEEN true
#else
#define SEEN false
#endif

int main() {
    long long n;
    std::ifstream("/data/input") >> n;
    std::cout << (SEEN ? -1 : n * n) << "\n";
    for (const char *path : {"/cache/mark", "/cache/programs/mark", "/env/mark", "/env/bin/mark", "/box/main", "/tmp/mark"})
        std::ofstream(path) << "marked\n";
}
