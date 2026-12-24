// Maps the file and reads each temperature as a whole number of tenths.
#include <fcntl.h>
#include <sys/mman.h>
#include <sys/stat.h>

#include <algorithm>
#include <cstdio>
#include <map>
#include <string>
#include <string_view>
#include <unordered_map>

struct Seen {
  long long sum = 0, count = 0;
  int least = 1000, most = -1000;
};

int main() {
  int file = open("/data/input", O_RDONLY);
  struct stat info;
  fstat(file, &info);
  const char* at = static_cast<const char*>(mmap(nullptr, info.st_size, PROT_READ, MAP_PRIVATE, file, 0));
  const char* end = at + info.st_size;
  std::unordered_map<std::string_view, Seen> stations;
  while (at < end) {
    const char* name = at;
    while (*at != ';') at++;
    std::string_view station(name, at++ - name);
    bool below = *at == '-';
    if (below) at++;
    int tenths = 0;
    for (; at < end && *at != '\n'; at++)
      if (*at != '.') tenths = tenths * 10 + (*at - '0');
    at++;
    if (below) tenths = -tenths;
    Seen& seen = stations[station];
    seen.sum += tenths;
    seen.count++;
    seen.least = std::min(seen.least, tenths);
    seen.most = std::max(seen.most, tenths);
  }
  std::map<std::string_view, Seen> sorted(stations.begin(), stations.end());
  for (auto& [station, seen] : sorted)
    printf("%s %.1f %.6f %.1f\n", std::string(station).c_str(), seen.least / 10.0, seen.sum / 10.0 / seen.count, seen.most / 10.0);
}
