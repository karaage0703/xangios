import Semantics

open Subleq

namespace Executor

abbrev State := Nat × Mem

-- Only the first 24 cells are physical. Extend the rest unchanged, as in Runs.
def Valid (p : List Op) (s : State) : Prop :=
  s.1 ≤ p.length ∧ ∀ i, i < 24 → fits (s.2 i)

def Encoded (p : List Op) : Prop :=
  1 ≤ p.length ∧ p.length ≤ 65535 ∧
  ∀ op ∈ p, op.1 ≤ 65535 ∧ op.2.1 ≤ 65535 ∧ op.2.2 ≤ 65535

inductive Output where
  | success (cells : Mem)
  | failure (cells : Mem)

def Output.cost : Output → Nat
  | .success _ => 0
  | .failure _ => 1

def Output.accepts (ok : Mem → Prop) : Output → Prop
  | .success m => ok m
  | .failure _ => False

variable {S : Type} {p : List Op}

-- The last end check costs zero. A rejected instruction counts as one attempt.
inductive Finishes (step : S → Output ⊕ S) : S → Nat → Output → Prop where
  | stop {s out} (h : step s = .inl out) : Finishes step s out.cost out
  | more {s t k out} (h : step s = .inr t) (rest : Finishes step t k out) :
      Finishes step s (k + 1) out

theorem unique_result {step : S → Output ⊕ S} {s k n a b}
    (left : Finishes step s k a) (right : Finishes step s n b) : k = n ∧ a = b := by
  induction left generalizing n b with
  | stop h =>
    cases right with
    | stop g => rw [h] at g; cases g; exact ⟨rfl, rfl⟩
    | more g _ => rw [h] at g; contradiction
  | more h _ ih =>
    cases right with
    | stop g => rw [h] at g; contradiction
    | more g rest =>
      rw [h] at g
      cases g
      obtain ⟨rfl, rfl⟩ := ih rest
      exact ⟨rfl, rfl⟩

def spec (code : List Op) (s : State) : Output ⊕ State :=
  let (pc, m) := s
  match code[pc]? with
  | none => .inl (.success m)  -- pc = N on Valid states
  | some (a, b, c) =>
    if a < 24 ∧ b < 24 ∧ pc < c ∧ c ≤ code.length then
      let d := m b - m a
      if -2147483648 ≤ d ∧ d ≤ 2147483647 then
        .inr ((if d ≤ 0 then c else pc + 1), put m b d)
      else .inl (.failure m)
    else .inl (.failure m)

theorem progress {s t : State} (v : Valid p s) (h : spec p s = .inr t) :
    Valid p t ∧ p.length - t.1 < p.length - s.1 := by
  obtain ⟨pc, m⟩ := s
  obtain ⟨_, cells⟩ := v
  simp only [spec] at h
  split at h
  · contradiction
  split at h
  · rename_i bounds
    split at h
    · rename_i safe
      cases h
      refine ⟨⟨?_, ?_⟩, ?_⟩
      · dsimp; split <;> omega
      · intro i hi
        simp only [put]
        split
        · exact safe
        · exact cells i hi
      · dsimp; split <;> omega
    · contradiction
  · contradiction

theorem terminates {s : State} (v : Valid p s) :
    ∃ k out, Finishes (spec p) s k out ∧ k ≤ p.length - s.1 := by
  cases h : spec p s with
  | inl out =>
    refine ⟨_, out, .stop h, ?_⟩
    cases out with
    | success => exact Nat.zero_le _
    | failure =>
      obtain ⟨pc, m⟩ := s
      have lt : pc < p.length := by
        apply Nat.lt_of_not_ge
        intro ge
        simp [spec, List.getElem?_eq_none ge] at h
      change 1 ≤ p.length - pc
      omega
  | inr t =>
    obtain ⟨vt, dec⟩ := progress v h
    obtain ⟨k, out, rest, bound⟩ := terminates vt
    exact ⟨_, out, .more h rest, by omega⟩
termination_by p.length - s.1

-- One unfolding of Runs, using the actual constructor guards.
theorem unfoldRuns {s : State} (v : Valid p s) (ok : Mem → Prop) :
    Runs p ok s.1 s.2 ↔
      (spec p s).elim (Output.accepts ok) (fun t => Runs p ok t.1 t.2) := by
  obtain ⟨pc, m⟩ := s
  change Runs p ok pc m ↔ _
  constructor
  · intro r
    cases r with
    | done post => simpa [spec, Output.accepts, Sum.elim] using post
    | step fetch bounds safe next =>
      unfold fits at safe
      simpa [spec, fetch, bounds, safe, Sum.elim] using next
  · simp only [spec]
    split
    · rename_i fetch
      have eq : pc = p.length := Nat.le_antisymm v.1 (List.getElem?_eq_none_iff.mp fetch)
      subst pc
      exact fun post => .done post
    · rename_i fetch
      split
      · rename_i bounds
        split
        · rename_i safe
          exact fun next => .step fetch bounds safe next
        · exact False.elim
      · exact False.elim

theorem runs_iff {s : State} {k out} (v : Valid p s)
    (run : Finishes (spec p) s k out) (ok : Mem → Prop) :
    Runs p ok s.1 s.2 ↔ out.accepts ok := by
  induction run with
  | stop h => rw [unfoldRuns v, h]; rfl
  | more h _ ih =>
    rw [unfoldRuns v, h]
    exact ih (progress v h).1

-- A separate machine-code check must establish this contract for each CPU.
-- A return observes status and working cells. Continuation must restore R.
def OneStep (code : List Op) (step : S → Output ⊕ S) (R : State → S → Prop) : Prop :=
  Encoded code → ∀ s x, Valid code s → R s x →
    match spec code s with
    | .inl out => step x = .inl out
    | .inr t => ∃ y, step x = .inr y ∧ R t y

theorem loop_correct {step : S → Output ⊕ S} {R : State → S → Prop}
    (one : OneStep p step R) (enc : Encoded p) {s : State} {x : S}
    (v : Valid p s) (rel : R s x) :
    ∃ k out, k ≤ p.length - s.1 ∧ Finishes (spec p) s k out ∧ Finishes step x k out ∧
      ∀ ok, Runs p ok s.1 s.2 ↔ out.accepts ok := by
  obtain ⟨k, out, run, bound⟩ := terminates v
  refine ⟨k, out, bound, run, ?_, runs_iff v run⟩
  clear bound
  induction run generalizing x with
  | stop h =>
    have endStep := one enc _ _ v rel
    rw [h] at endStep
    exact .stop endStep
  | more h _ ih =>
    have next := one enc _ _ v rel
    rw [h] at next
    obtain ⟨y, hy, ry⟩ := next
    exact .more hy (ih (progress v h).1 ry)

end Executor
