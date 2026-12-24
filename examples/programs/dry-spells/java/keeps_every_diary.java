import java.io.*;
import java.nio.file.*;
import java.util.*;

public class Main {
    public static void main(String[] args) throws IOException {
        StringTokenizer in = new StringTokenizer(Files.readString(Path.of("/data/input")));
        int n = Integer.parseInt(in.nextToken()), longest = 0, spell = 0;
        int[] days = new int[n];
        for (int i = 0; i < n; i++) days[i] = Integer.parseInt(in.nextToken());
        List<int[]> diary = new ArrayList<>();
        long total = 0;
        for (int i = 0; i < n; i++) {
            if (i < 12000) diary.add(Arrays.copyOf(days, i + 1));
            int today = i < 12000 ? diary.get(i)[i] : days[i];
            total += today;
            spell = today == 0 ? spell + 1 : 0;
            longest = Math.max(longest, spell);
        }
        System.out.println(total + " " + longest);
    }
}
