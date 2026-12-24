import com.google.common.math.BigIntegerMath;
import java.nio.file.Files;
import java.nio.file.Path;

public class Digits {
    public static void main(String[] args) throws Exception {
        int n = Integer.parseInt(Files.readString(Path.of("/data/input")).trim());
        System.out.println(BigIntegerMath.factorial(n).toString().chars().map(c -> c - '0').sum());
    }
}
