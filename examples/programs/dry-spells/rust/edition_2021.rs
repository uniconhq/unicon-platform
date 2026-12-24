use std::fs;

fn main() {
    let input = fs::read_to_string("/data/input").unwrap();
    let days: Vec<i64> = input.split_whitespace().skip(1).map(|word| word.parse().unwrap()).collect();
    let mut gen = 0i64;
    let mut longest = 0i64;
    for &rain in &days {
        gen = if rain == 0 { gen + 1 } else { 0 };
        for each in [gen, longest].into_iter() {
            let each: i64 = each;
            longest = longest.max(each);
        }
    }
    println!("{} {}", days.iter().sum::<i64>(), longest);
}
