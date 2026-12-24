"""How many people the site takes at once. `scripts/load-site.py` runs it:

    rush         a contest from its opening to its last result, 500 people by default
    grading      a result on a quiet site, and how many a minute the machines give
    uploads      300 small files at once, then 20 of 500 MB
    sign-ins     40 people behind one address
    leaderboard  one with hundreds of submissions for each contestant

It answers two questions apart. Whether the site takes the people is told by its
answers' times, its errors and what it kept, however long the queue for the
machines gets. How fast machines grade is told by `grading` alone. Run on one
computer, neither says how fast a real server is: the contestants, the site and
the machines share its processors."""
