using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;

class DrySpells
{
    static void Main()
    {
        var words = File.ReadAllText("/data/input").Split((char[])null, StringSplitOptions.RemoveEmptyEntries);
        var days = words.Skip(1).Select(int.Parse).ToArray();
        var diary = new List<int[]>();
        long total = 0;
        int longest = 0, spell = 0;
        for (var i = 0; i < days.Length; i++)
        {
            if (i < 12000) diary.Add(days[..(i + 1)]);
            var today = i < 12000 ? diary[i][i] : days[i];
            total += today;
            spell = today == 0 ? spell + 1 : 0;
            longest = Math.Max(longest, spell);
        }
        Console.WriteLine($"{total} {longest}");
    }
}
