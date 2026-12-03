import Std

namespace Snapshot

/-- The namespace, step and per-attempt identifier are folded into one key. -/
structure Shard where
  key : Nat
  intact : Bool
  deriving DecidableEq, Repr

structure Candidate where
  key : Nat
  published : Bool
  model : Option Shard
  optim : Option Shard
  deriving DecidableEq, Repr

def partOK (key : Nat) : Option Shard → Bool
  | none => false
  | some s => (s.key == key) && s.intact

def accepts (c : Candidate) : Bool :=
  c.published && partOK c.key c.model && partOK c.key c.optim

/-- Disk enumeration supplies candidates in descending step order. -/
def recover : List Candidate → Option Candidate
  | [] => none
  | c :: cs => if accepts c then some c else recover cs

theorem part_spec (k : Nat) (s : Option Shard) :
    partOK k s = true ↔ ∃ p, s = some p ∧ p.key = k ∧ p.intact = true := by
  cases s <;> simp [partOK]

theorem selection (xs : List Candidate) (c : Candidate)
    (h : recover xs = some c) : c ∈ xs ∧ accepts c = true := by
  induction xs with
  | nil => simp [recover] at h
  | cons x xs ih =>
    by_cases hx : accepts x = true
    · simp [recover, hx] at h
      subst c
      exact ⟨List.mem_cons_self, hx⟩
    · simp [recover, hx] at h
      obtain ⟨hm, ha⟩ := ih h
      exact ⟨List.mem_cons_of_mem x hm, ha⟩

theorem restore_sound (xs : List Candidate) (c : Candidate)
    (h : recover xs = some c) :
    c ∈ xs ∧ c.published = true ∧
    (∃ p, c.model = some p ∧ p.key = c.key ∧ p.intact = true) ∧
    (∃ q, c.optim = some q ∧ q.key = c.key ∧ q.intact = true) := by
  obtain ⟨hm, ha⟩ := selection xs c h
  simp only [accepts, Bool.and_eq_true, part_spec] at ha
  exact ⟨hm, ha.1.1, ha.1.2, ha.2⟩

theorem skip_invalid_prefix (bad : List Candidate) (c : Candidate) (rest : List Candidate)
    (hb : ∀ x ∈ bad, accepts x = false) (hc : accepts c = true) :
    recover (bad ++ c :: rest) = some c := by
  induction bad with
  | nil => simp [recover, hc]
  | cons x xs ih =>
    have hx := hb x (by simp)
    have hs : ∀ y ∈ xs, accepts y = false := fun y hy => hb y (by simp [hy])
    simpa [recover, hx] using ih hs

def variants : List (Option Shard) :=
  [none, some ⟨2,true⟩, some ⟨1,false⟩, some ⟨1,true⟩]

def truth : List Nat :=
  [false,true].flatMap fun pub =>
    variants.flatMap fun m =>
      variants.map fun o =>
        let old : Candidate := ⟨0,true,some ⟨0,true⟩,some ⟨0,true⟩⟩
        let fresh : Candidate := ⟨1,pub,m,o⟩
        ((recover [fresh,old]).map Candidate.key).getD 99

#eval truth
#print axioms restore_sound
#print axioms skip_invalid_prefix

end Snapshot
