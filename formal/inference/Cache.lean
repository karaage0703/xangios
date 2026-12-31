import Std

namespace Inference

def localSize (L W A S : Nat) := min L W * A * S
def cacheSize (L W A B S : Nat) := localSize L W A S + L * B * S

def localAddr (W A S j l k : Nat) := (j % W * A + l) * S + k
def fullAddr (L W A B S j l k : Nat) :=
  localSize L W A S + (j * B + l) * S + k

private theorem pack_lt {x y b r : Nat} (hx : x < y) (hr : r < b) :
    x * b + r < y * b := by
  have h := Nat.mul_le_mul_right b (Nat.succ_le_of_lt hx)
  rw [Nat.succ_mul] at h
  omega

private theorem pack_unique {x y b r t : Nat} (hr : r < b) (ht : t < b)
    (h : x * b + r = y * b + t) : x = y ∧ r = t := by
  have e : x = y := by
    rcases Nat.lt_trichotomy x y with hxy | he | hyx
    · have := pack_lt hxy hr
      omega
    · exact he
    · have := pack_lt hyx ht
      omega
  subst y
  exact ⟨rfl, Nat.add_left_cancel h⟩

variable {L W A B S p j i l m k n : Nat}

theorem local_bound (hW : 0 < W) (hj : j < L) (hl : l < A) (hk : k < S) :
    localAddr W A S j l k < localSize L W A S := by
  have hs : j % W < min L W :=
    Nat.lt_min.mpr ⟨Nat.lt_of_le_of_lt (Nat.mod_le j W) hj, Nat.mod_lt j hW⟩
  exact pack_lt (pack_lt hs hl) hk

theorem full_bound (hj : j < L) (hl : l < B) (hk : k < S) :
    localSize L W A S ≤ fullAddr L W A B S j l k ∧
    fullAddr L W A B S j l k < cacheSize L W A B S := by
  have := pack_lt (pack_lt hj hl) hk
  unfold fullAddr cacheSize
  omega

theorem regions_separate (hW : 0 < W) (hj : j < L) (hl : l < A) (hk : k < S) :
    localAddr W A S j l k < fullAddr L W A B S i m n := by
  have := local_bound hW hj hl hk
  unfold fullAddr
  omega

/-- The backward offset is less than W, so one correction suffices. -/
theorem local_wrap (hj : j ≤ p) (hw : p - j < W) :
    let d : Int := ↑(p % W) - ↑(p - j)
    (if d < 0 then d + ↑W else d) = ↑(j % W) := by
  have hs := Nat.mod_lt j (show 0 < W by omega)
  have hp : p % W = (j % W + (p - j)) % W := by
    rw [← Nat.mod_eq_of_lt hw, ← Nat.add_mod, Nat.add_sub_of_le hj]
  dsimp only
  by_cases h : j % W + (p - j) < W
  · rw [Nat.mod_eq_of_lt h] at hp
    split <;> omega
  · have hlt : j % W + (p - j) - W < W := by omega
    rw [Nat.mod_eq_sub_mod (Nat.le_of_not_lt h), Nat.mod_eq_of_lt hlt] at hp
    split <;> omega

theorem local_unique (hj : j ≤ p) (hwj : p - j < W) (hi : i ≤ p) (hwi : p - i < W)
    (hl : l < A) (hm : m < A) (hk : k < S) (hn : n < S)
    (h : localAddr W A S j l k = localAddr W A S i m n) :
    j = i ∧ l = m ∧ k = n := by
  unfold localAddr at h
  obtain ⟨hx, ek⟩ := pack_unique hk hn h
  obtain ⟨hs, el⟩ := pack_unique hl hm hx
  refine ⟨?_, el, ek⟩
  have wj := local_wrap hj hwj
  have wi := local_wrap hi hwi
  dsimp only at wj wi
  split at wj <;> split at wi <;> omega

theorem full_unique (hl : l < B) (hm : m < B) (hk : k < S) (hn : n < S)
    (h : fullAddr L W A B S j l k = fullAddr L W A B S i m n) :
    j = i ∧ l = m ∧ k = n := by
  unfold fullAddr at h
  rw [Nat.add_assoc, Nat.add_assoc, Nat.add_left_cancel_iff] at h
  obtain ⟨hx, ek⟩ := pack_unique hk hn h
  obtain ⟨ej, el⟩ := pack_unique hl hm hx
  exact ⟨ej, el, ek⟩

theorem local_visible (hW : 0 < W) :
    (p - (W - 1) ≤ j ∧ j ≤ p) ↔ (j ≤ p ∧ p - j < W) := by
  omega

theorem local_size (hW : 0 < W) :
    p + 1 - (p - (W - 1)) = min (p + 1) W := by
  omega

theorem full_future (hj : j ≤ p) (hi : p < i) (hl : l < B) (hk : k < S) :
    fullAddr L W A B S j l k < fullAddr L W A B S i m n := by
  have h₁ := pack_lt (Nat.lt_of_le_of_lt hj hi) hl
  have h₂ := pack_lt (show j * B + l < i * B + m by omega) hk
  unfold fullAddr
  omega

theorem kv_separate {V u v : Nat} (hu : u < V) (hv : v < V) :
    localAddr W A (2 * V) j l u < localAddr W A (2 * V) j l (V + v) ∧
    fullAddr L W A B (2 * V) j l u < fullAddr L W A B (2 * V) j l (V + v) ∧
    V + v < 2 * V := by
  unfold localAddr fullAddr
  omega

#print axioms local_bound
#print axioms full_bound
#print axioms regions_separate
#print axioms local_wrap
#print axioms local_unique
#print axioms full_unique
#print axioms local_visible
#print axioms local_size
#print axioms full_future
#print axioms kv_separate

end Inference
