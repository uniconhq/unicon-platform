using System;
using System.IO;
using System.Linq;

class DrySpells
{
    static void Main()
    {
        var words = File.ReadAllText("/data/input").Split((char[])null, StringSplitOptions.RemoveEmptyEntries);
        var days = words.Skip(1).Select(int.Parse).ToArray();
        long total = 0, longest = 0;
        var day = 0;
        while (day < days.Length)
        {
            long spell = 0;
            while (days[day] == 0) spell++;
            longest = Math.Max(longest, spell);
            total += days[day++];
        }
        Console.WriteLine($"{total} {longest}");
    }
}
