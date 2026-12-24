import java.nio.file.*;
import java.util.*;
import org.apache.commons.math3.linear.*;
import org.apache.commons.math3.stat.descriptive.DescriptiveStatistics;
import org.apache.commons.math3.stat.regression.SimpleRegression;

public class Maths {
    public static void main(String[] args) throws Exception {
        var line = new SimpleRegression();
        var heights = new DescriptiveStatistics();
        for (String row : Files.readAllLines(Path.of("/data/input")).subList(1, 6)) {
            String[] pair = row.split(",");
            line.addData(Double.parseDouble(pair[0]), Double.parseDouble(pair[1]));
            heights.addValue(Double.parseDouble(pair[1]));
        }
        var solved = new LUDecomposition(new Array2DRowRealMatrix(new double[][] {{1, 1}, {2, -1}})).getSolver()
            .solve(new ArrayRealVector(new double[] {5, 1}));
        System.out.printf(Locale.ROOT, "%.2f %.2f %.2f %.2f %.2f%n", line.getIntercept(), line.getSlope(), heights.getVariance(), solved.getEntry(0), solved.getEntry(1));
    }
}
