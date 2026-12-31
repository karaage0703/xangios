import Lean

namespace Subleq

abbrev Op := Nat × Nat × Nat
abbrev Mem := Nat → Int

def fits (v : Int) : Prop := -2147483648 ≤ v ∧ v ≤ 2147483647
def put (m : Mem) (j : Nat) (v : Int) : Mem := fun k => if k = j then v else m k

-- A finite, successful execution. Invalid accesses, invalid branches and
-- arithmetic overflow have no constructor. Only reaching the end can succeed.
inductive Runs (code : List Op) (ok : Mem → Prop) : Nat → Mem → Prop where
  | done {m : Mem} (h : ok m) : Runs code ok code.length m
  | step {pc a b c : Nat} {m : Mem}
      (fetch : code[pc]? = some (a, b, c))
      (bounds : a < 24 ∧ b < 24 ∧ pc < c ∧ c ≤ code.length)
      (safe : fits (m b - m a))
      (next : Runs code ok (if m b - m a ≤ 0 then c else pc + 1)
        (put m b (m b - m a))) : Runs code ok pc m

end Subleq
