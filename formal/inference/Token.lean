import Std

namespace Inference

-- Mathematical integers. The table lookup and machine step are external premises.
structure Term where
  h : Int
  l : Int
  x : Int
  high : -128 ≤ h ∧ h ≤ 127
  low : -128 ≤ l ∧ l ≤ 127

def Term.q (t : Term) : Int := 256 * t.h + t.l

def foldStep (s : Int × Int) (t : Term) : Int × Int :=
  (s.1 - (-t.h * t.x), s.2 - (-t.l * t.x))

def combine (s : Int × Int) : Int := 256 * s.1 + s.2

theorem fold_from (ts : List Term) (s : Int × Int) :
    combine (ts.foldl foldStep s) =
      combine s + (ts.map fun t => t.q * t.x).sum := by
  induction ts generalizing s with
  | nil => simp
  | cons t ts ih =>
    rw [List.foldl_cons, ih, List.map_cons, List.sum_cons]
    simp only [combine, foldStep, Term.q, Int.neg_mul, Int.add_mul, Int.mul_assoc]
    omega

theorem fold_exact (ts : List Term) :
    combine (ts.foldl foldStep (0, 0)) = (ts.map fun t => t.q * t.x).sum := by
  rw [fold_from]
  simp [combine]

-- Resume each row with the two partial sums from the preceding column
-- slice. No reassociation or permutation of the terms is needed.
theorem fold_tiles (tiles : List (List Term)) (s : Int × Int) :
    tiles.foldl (fun state tile => tile.foldl foldStep state) s =
      tiles.flatten.foldl foldStep s := by
  induction tiles generalizing s with
  | nil => rfl
  | cons tile rest ih =>
    rw [List.foldl_cons, ih, List.flatten_cons, List.foldl_append]

structure State where
  best : Int
  index : Nat
  next : Nat

def threshold : Int := -(2^29)
def init : State := ⟨threshold, 0, 0⟩

def step (s : State) (score : Int) : State :=
  if score > s.best then ⟨score, s.next, s.next + 1⟩
  else ⟨s.best, s.index, s.next + 1⟩

def argmax (xs : List Int) : State := xs.foldl step init

def FirstMax (xs : List Int) (s : State) : Prop :=
  s.next = xs.length ∧ s.index < xs.length ∧ xs[s.index]? = some s.best ∧
  (∀ y ∈ xs, y ≤ s.best) ∧
  (∀ i y, xs[i]? = some y → y = s.best → s.index ≤ i)

theorem extend (xs : List Int) (s : State) (x : Int) (ok : FirstMax xs s) :
    FirstMax (xs ++ [x]) (step s x) := by
  obtain ⟨hn, hi, hit, upper, first⟩ := ok
  unfold step
  split
  · simp only [FirstMax, hn, List.length_append, List.length_singleton]
    refine ⟨True.intro, by omega, ?_, ?_, ?_⟩
    · rw [List.getElem?_append_right (by omega)]
      simp
    · intro y hy
      simp only [List.mem_append, List.mem_singleton] at hy
      rcases hy with hy | rfl
      · have := upper y hy
        omega
      · exact Int.le_refl _
    · intro i y hy eq
      apply Nat.le_of_not_gt
      intro lt
      rw [List.getElem?_append_left lt] at hy
      have := upper y (List.mem_of_getElem? hy)
      omega
  · simp only [FirstMax, hn, List.length_append, List.length_singleton]
    refine ⟨True.intro, by omega, ?_, ?_, ?_⟩
    · rw [List.getElem?_append_left hi, hit]
    · intro y hy
      simp only [List.mem_append, List.mem_singleton] at hy
      rcases hy with hy | rfl
      · exact upper y hy
      · omega
    · intro i y hy eq
      by_cases lt : i < xs.length
      · rw [List.getElem?_append_left lt] at hy
        exact first i y hy eq
      · omega

private theorem scan (ys xs : List Int) (s : State) (ok : FirstMax xs s) :
    FirstMax (xs ++ ys) (ys.foldl step s) := by
  induction ys generalizing xs s with
  | nil => simpa
  | cons y ys ih =>
    simpa using ih (xs ++ [y]) (step s y) (extend xs s y ok)

theorem argmax_first (xs : List Int) (ne : xs ≠ [])
    (above : ∀ x ∈ xs, threshold < x) : FirstMax xs (argmax xs) := by
  cases xs with
  | nil => contradiction
  | cons x ys =>
    have hx := above x (by simp)
    have start : FirstMax [x] (step init x) := by
      simp [FirstMax, step, init, hx]
    simpa [argmax] using scan ys [x] (step init x) start

#print axioms fold_exact
#print axioms fold_tiles
#print axioms argmax_first
end Inference
