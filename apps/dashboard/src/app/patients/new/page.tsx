"use client";

import { useRouter } from "next/navigation";
import { FormEvent, useState } from "react";

import { useApi } from "@/lib/api";
import type { Prescription } from "@/lib/types";

/** Add patient + prescription (FR-T-08). Invite links come in Phase 8 (FR-T-14). */
export default function NewPatientPage() {
  const api = useApi();
  const router = useRouter();
  const [name, setName] = useState("");
  const [rx, setRx] = useState<Prescription>({
    exercise: "bicep_curl",
    limb: "right",
    sessions_per_week: 5,
    reps_per_set: 10,
    target_rom_deg: 130,
  });
  const [error, setError] = useState<string | null>(null);

  async function submit(e: FormEvent) {
    e.preventDefault();
    try {
      const { patient_id } = await api<{ patient_id: string }>("/pt/patients", {
        method: "POST",
        body: JSON.stringify({ name, prescription: rx }),
      });
      router.push(`/patients/${patient_id}`);
    } catch (err) {
      setError((err as Error).message);
    }
  }

  const num = (k: keyof Prescription) => (e: React.ChangeEvent<HTMLInputElement>) =>
    setRx({ ...rx, [k]: Number(e.target.value) });

  return (
    <>
      <h1>Add patient</h1>
      <form className="form card" onSubmit={submit}>
        <label>Name<input required value={name} onChange={(e) => setName(e.target.value)} /></label>
        <label>
          Arm
          <select value={rx.limb} onChange={(e) => setRx({ ...rx, limb: e.target.value as Prescription["limb"] })}>
            <option value="right">Right</option>
            <option value="left">Left</option>
          </select>
        </label>
        <label>Sessions per week<input type="number" min={1} max={14} value={rx.sessions_per_week} onChange={num("sessions_per_week")} /></label>
        <label>Reps per set<input type="number" min={8} max={15} value={rx.reps_per_set} onChange={num("reps_per_set")} /></label>
        <label>Target range of motion (degrees)<input type="number" min={30} max={180} value={rx.target_rom_deg} onChange={num("target_rom_deg")} /></label>
        {error && <p className="error">{error}</p>}
        <button className="primary" type="submit">Add patient</button>
      </form>
    </>
  );
}
