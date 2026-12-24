import com.google.common.base.Joiner;
import com.google.common.collect.ImmutableSortedMultiset;
import com.google.gson.Gson;
import java.nio.file.*;
import java.util.*;

public class Shop {
    record Day(TreeMap<String, Integer> stock, List<String> sold) {}

    public static void main(String[] args) throws Exception {
        Day day = new Gson().fromJson(Files.readString(Path.of("/data/input")), Day.class);
        var sold = ImmutableSortedMultiset.copyOf(day.sold());
        List<String> words = new ArrayList<>(), left = new ArrayList<>();
        for (var entry : sold.entrySet()) words.add(entry.getElement() + " " + entry.getCount());
        day.stock().forEach((fruit, had) -> left.add(fruit + " " + (had - sold.count(fruit))));
        System.out.println(Joiner.on(' ').join(words) + " | " + Joiner.on(' ').join(left));
    }
}
