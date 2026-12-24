import java.io.*;
import java.nio.file.*;
import java.util.*;

public class Main {
    public static void main(String[] args) throws IOException {
        StringTokenizer in = new StringTokenizer(Files.readString(Path.of("/data/input")));
        int n = Integer.parseInt(in.nextToken());
        int[] days = new int[n];
        for (int i = 0; i < n; i++) days[i] = Integer.parseInt(in.nextToken());
        long total = 0, longest = 0;
        int day = 0;
        while (day < n) {
            long spell = 0;
            while (days[day] == 0) spell++;
            longest = Math.max(longest, spell);
            total += days[day++];
        }
        System.out.println(total + " " + longest);
    }
}
