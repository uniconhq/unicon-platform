// The nearest roof next, then turns stretches of the tour round while that is shorter.
use std::fs;

fn main() {
    let text = fs::read_to_string("/data/input").unwrap();
    let v: Vec<i64> = text.split_whitespace().map(|w| w.parse().unwrap()).collect();
    let n = v[0] as usize;
    let far = |a: usize, b: usize| (v[1 + 2 * a] - v[1 + 2 * b]).abs() + (v[2 + 2 * a] - v[2 + 2 * b]).abs();
    let mut tour = vec![0usize];
    let mut left: Vec<usize> = (1..n).collect();
    while !left.is_empty() {
        let here = *tour.last().unwrap();
        let at = (0..left.len()).min_by_key(|&i| (far(here, left[i]), left[i])).unwrap();
        tour.push(left.remove(at));
    }
    let mut shorter = true;
    while shorter {
        shorter = false;
        for i in 0..n - 1 {
            for j in i + 2..n {
                let (a, b, c, d) = (tour[i], tour[i + 1], tour[j], tour[(j + 1) % n]);
                if a != d && far(a, c) + far(b, d) < far(a, b) + far(c, d) {
                    tour[i + 1..=j].reverse();
                    shorter = true;
                }
            }
        }
    }
    for roof in tour {
        println!("{}", roof + 1);
    }
}
