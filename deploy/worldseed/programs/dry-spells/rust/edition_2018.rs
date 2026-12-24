use std::fs;

trait Watch {
    fn see(&mut self, rain: i64);
}

struct Spell {
    now: i64,
    longest: i64,
}

impl Watch for Spell {
    fn see(&mut self, rain: i64) {
        self.now = if rain == 0 { self.now + 1 } else { 0 };
        self.longest = self.longest.max(self.now);
    }
}

fn look(watch: &mut Watch, days: &[i64]) {
    for &rain in days {
        watch.see(rain);
    }
}

#[allow(dead_code)]
async fn tomorrow() -> i64 {
    0
}

fn main() {
    let input = fs::read_to_string("/data/input").unwrap();
    let days: Vec<i64> = input.split_whitespace().skip(1).map(|word| word.parse().unwrap()).collect();
    let mut spell = Spell { now: 0, longest: 0 };
    look(&mut spell, &days);
    println!("{} {}", days.iter().sum::<i64>(), spell.longest);
}
