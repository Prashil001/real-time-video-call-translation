import {
  addDoc,
  collection,
  deleteDoc,
  doc,
  onSnapshot,
  orderBy,
  query,
  serverTimestamp,
  setDoc,
} from "firebase/firestore";

import { db } from "./firebase";

function participantsCollection(roomId) {
  return collection(db, "rooms", roomId, "participants");
}

function signalsCollection(roomId) {
  return collection(db, "rooms", roomId, "signals");
}

export async function createOrJoinRoom({ roomId, userId, displayName }) {
  const roomRef = doc(db, "rooms", roomId);
  await setDoc(roomRef, { updatedAt: serverTimestamp() }, { merge: true });
  await setDoc(
    doc(participantsCollection(roomId), userId),
    {
      id: userId,
      displayName: displayName || "Guest",
      joinedAt: serverTimestamp(),
    },
    { merge: true },
  );
}

export function listenForParticipants(roomId, currentUserId, callback) {
  return onSnapshot(participantsCollection(roomId), (snapshot) => {
    snapshot.docChanges().forEach((change) => {
      if (change.type === "removed") {
        return;
      }

      const participant = change.doc.data();
      if (participant.id !== currentUserId) {
        callback(participant);
      }
    });
  });
}

export async function sendSignal(roomId, signal) {
  await addDoc(signalsCollection(roomId), {
    ...signal,
    createdAt: serverTimestamp(),
  });
}

export function listenForSignals(roomId, currentUserId, callback) {
  const orderedSignals = query(signalsCollection(roomId), orderBy("createdAt", "asc"));

  return onSnapshot(orderedSignals, (snapshot) => {
    snapshot.docChanges().forEach(async (change) => {
      if (change.type !== "added") {
        return;
      }

      const signal = change.doc.data();
      if (signal.to !== currentUserId) {
        return;
      }

      callback(signal);
      await deleteDoc(change.doc.ref);
    });
  });
}

export async function cleanupParticipant(roomId, userId) {
  await deleteDoc(doc(participantsCollection(roomId), userId));
}
