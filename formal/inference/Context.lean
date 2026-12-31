import Std

namespace Inference

abbrev RAM := Nat → Nat
-- The predictor receives the position and the ID read at that position.
abbrev Predictor := Nat → Nat → Nat

structure State where
  ram : RAM
  generated : Nat

def step (a : Nat) (predict : Predictor) (p : Nat) (s : State) : State :=
  let id := s.ram p
  if a - 1 ≤ p then
    ⟨fun i => if i = p + 1 then predict p id else s.ram i, s.generated + 1⟩
  else s

-- State immediately before reading position p, after p completed steps.
def run (a : Nat) (predict : Predictor) (initial : RAM) : Nat → State
  | 0 => ⟨initial, 0⟩
  | p + 1 => step a predict p (run a predict initial p)

variable (a : Nat) (predict : Predictor) (initial : RAM)

def input (p : Nat) := (run a predict initial p).ram p

theorem prefill {p : Nat} (h : p < a - 1) :
    run a predict initial (p + 1) = run a predict initial p := by
  simp [run, step, Nat.not_le.mpr h]

theorem feedback {p : Nat} (h : a - 1 ≤ p) :
    input a predict initial (p + 1) = predict p (input a predict initial p) ∧
    ∀ i, i ≠ p + 1 →
      (run a predict initial (p + 1)).ram i = (run a predict initial p).ram i := by
  simp [input, run, step, h]
  <;> grind

theorem prompt_preserved (p : Nat) {i : Nat} (hi : i < a) :
    (run a predict initial p).ram i = initial i := by
  induction p with
  | zero => rfl
  | succ p ih =>
    by_cases h : a - 1 ≤ p
    · exact ((feedback a predict initial h).2 i (by omega)).trans ih
    · rw [prefill a predict initial (by omega)]
      exact ih

theorem read_source (p : Nat) :
    (p < a → input a predict initial p = initial p) ∧
    (1 ≤ a → a ≤ p →
      input a predict initial p = predict (p - 1) (input a predict initial (p - 1))) := by
  constructor
  · exact fun h => prompt_preserved a predict initial p h
  · intro ha hp
    cases p with
    | zero => omega
    | succ q => exact (feedback a predict initial (p := q) (by omega)).1

theorem count (p : Nat) :
    (run a predict initial p).generated = p - (a - 1) := by
  induction p with
  | zero => simp [run]
  | succ p ih =>
    simp only [run, step]
    split <;> simp only [ih] <;> omega

theorem access_bounds {N b p : Nat} (limit : a + b - 1 ≤ N)
    (hp : p < a + b - 1) :
    p < N ∧ (a - 1 ≤ p → a ≤ p + 1 ∧ p + 1 ≤ N) := by
  omega

theorem finish {N b : Nat} (ha : 1 ≤ a) (hb : 1 ≤ b) (limit : a + b - 1 ≤ N) :
    let len := a + b - 1
    (run a predict initial len).generated = b ∧
    a ≤ len ∧ len ≤ N ∧
    (run a predict initial len).ram len =
      predict (len - 1) (input a predict initial (len - 1)) := by
  dsimp only
  rw [count]
  exact ⟨by omega, by omega, limit, (read_source a predict initial _).2 ha (by omega)⟩

-- At position p the next predicted ID has been written, but a terminator
-- is excluded from the visible prefix and must not feed a further step.
theorem stop_count {p b : Nat} (ha : 1 ≤ a) (start : a - 1 ≤ p)
    (budget : p < a + b - 1) :
    (run a predict initial p).generated = p + 1 - a ∧
    p + 1 - a < b ∧ a + (p + 1 - a) = p + 1 ∧
    (p : Int) - ((a : Int) - 2) - 1 = ((p + 1 - a : Nat) : Int) := by
  rw [count]
  omega

-- A state includes the private KV history of a layer. Inputs and outputs
-- can carry both a position and a hidden vector. Composing any two adjacent
-- layers in position order gives the same histories and hidden vectors as
-- scanning the entire batch through each layer separately.
def sweep {S X Y : Type} (f : S → X → S × Y) (s : S) : List X → S × List Y
  | [] => (s, [])
  | x :: xs =>
      let (s', y) := f s x
      let (last, ys) := sweep f s' xs
      (last, y :: ys)

def pairLayers {S T X Y Z : Type} (f : S → X → S × Y) (g : T → Y → T × Z)
    (st : S × T) (x : X) : (S × T) × Z :=
  let (s', y) := f st.1 x
  let (t', z) := g st.2 y
  ((s', t'), z)

theorem layer_order {S T X Y Z : Type} (f : S → X → S × Y) (g : T → Y → T × Z)
    (s : S) (t : T) (xs : List X) :
    sweep (pairLayers f g) (s, t) xs =
      let (s', ys) := sweep f s xs
      let (t', zs) := sweep g t ys
      ((s', t'), zs) := by
  induction xs generalizing s t with
  | nil => rfl
  | cons x xs ih =>
      simp only [sweep, pairLayers, ih]

theorem batch_slice {first last i width count : Nat}
    (endBound : last ≤ first + count - 1) (lo : first ≤ i) (hi : i ≤ last)
    (nonempty : count > 0) :
    (i - first) * width + width ≤ count * width := by
  rw [← Nat.succ_mul]
  exact Nat.mul_le_mul_right width (by omega)

#print axioms stop_count
#print axioms layer_order
#print axioms batch_slice
#print axioms prefill
#print axioms feedback
#print axioms prompt_preserved
#print axioms read_source
#print axioms count
#print axioms access_bounds
#print axioms finish

end Inference
