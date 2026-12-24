use std::fs;

fn main() {
    let text = fs::read_to_string("/data/input").unwrap();
    let v: Vec<u64> = text.split_whitespace().map(|w| w.parse().unwrap()).collect();
    println!("{}", (v[0] - v[0] / 3) * v[1]);
}
