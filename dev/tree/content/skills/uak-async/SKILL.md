---
name: uak-async
description: "Use when writing or auditing multithreaded Unreal C++ code: enforcing Game Thread UObject/UWorld/Slate boundaries, UE::Tasks::Launch and FPipe chains, marshalling back via AsyncTask with TWeakObjectPtr guards, ParallelFor, FRunnable shutdown safety, FTSTicker, and deadlock/race audits."
requires: [cpp]
roles: [systems-engineer, gameplay-engineer, code-reviewer]
---
# Async, multithreading and `UE::Tasks`

Commands below use the POSIX launcher; cmd/PowerShell users run `{{ paths.uak_cmd }}` with the same arguments.

**Read-only reviewers (`code-reviewer`):** run Section 5 (Concurrency audit checklist) only and report findings without editing files. Copy-ready `UE::Tasks::Launch`, `FPipe`, `AsyncTask`, and `FTSTicker` patterns: `references/async-patterns.md`.

## 1. Strict Unreal thread boundaries (never violate)
- **Game Thread ONLY:** `NewObject`, `SpawnActor`, `Destroy`, `AddToRoot`, mutating any `UPROPERTY` / `UObject` / `AActor` / `UActorComponent`, `UWorld` queries/mutations (unless explicitly documented thread-safe), Blueprint execution, and Slate/UMG mutations.
- **Worker threads:** operate strictly on **plain C++ value types / copied POD buffers** (`TArray<FVector>`, `TArray<uint8>`, raw structs, `TSharedPtr` to non-UObject data). Copy input data out of `UObject`s on the Game Thread before launching work; never dereference `UObject*` or `TWeakObjectPtr::Get()` on a worker thread (GC can run concurrently!).
- Assert thread assumptions explicitly: `check(IsInGameThread());` at entry points that touch UObjects/UWorld.

## 2. Choose the right UE5 concurrency primitive
| Need | Primitive | Key rule |
|---|---|---|
| One-off or chained background compute | `UE::Tasks::Launch(UE_SOURCE_LOCATION, ...)` (`Tasks/Task.h`) | Pass prerequisites (`UE::Tasks::Prerequisites(TaskA, TaskB)`); avoid blocking Game Thread with `.Wait()` on slow work |
| Ordered non-overlapping async jobs (e.g. file/DB queue) | `UE::Tasks::FPipe` (`Pipe.Launch(...)`) | Guarantees tasks on the same pipe never execute concurrently without holding an OS mutex |
| Data-parallel array transform | `ParallelFor(Count, [&](int32 Index) { ... })` | Pre-size output array; write only to `Out[Index]` with no shared mutable state or UObject calls |
| Long-lived dedicated blocking I/O / socket loop | `FRunnable` + `FRunnableThread::Create` | Implement `Stop()` with `TAtomic<bool> bShouldStop`, call `Thread->Kill(true)` / `WaitForCompletion()` on shutdown before destroying the owner |
| Periodic Game-Thread callback outside actors | `FTSTicker::GetCoreTicker().AddTicker(...)` (`Containers/Ticker.h`) | Replaces removed `FTicker`; always store `FTSTicker::FDelegateHandle` and call `RemoveTicker` in `Deinitialize`/`EndPlay` |

## 3. Marshalling results safely back to the Game Thread
Always hand computed plain data back to the Game Thread using `AsyncTask(ENamedThreads::GameThread, ...)` with `MoveTemp` and a `TWeakObjectPtr` (or `TWeakPtr` for non-UObjects) guard:
- Capture `WeakThis = TWeakObjectPtr<ThisClass>(this)` **before** leaving the Game Thread (never construct a `TWeakObjectPtr` from a raw `UObject*` on a worker thread!).
- Inside the Game-Thread lambda, check `if (!WeakThis.IsValid()) { return; }` before applying results.

## 4. Synchronization and shutdown hygiene
- Prefer lock-free message passing (`TQueue<T, EQueueMode::Mpsc>` / `FPipe` / immutable snapshots) over shared locks.
- When shared state needs a lock, use `FCriticalSection` + `FScopeLock`, keep critical sections tiny (no I/O, no callbacks, no nested locks in inconsistent order), and never lock across `AsyncTask` waits.
- Cancel or drain in-flight tasks/pipes/threads cleanly during `Deinitialize()`, `EndPlay()`, or `ShutdownModule()` so worker lambdas never touch freed memory after PIE stops.

## 5. Read-only concurrency audit checklist (for `code-reviewer`)
Report findings as High/Medium/Low without editing files:
1. Any `UObject*`, `AActor*`, `UWorld*`, `NewObject`, `SpawnActor`, or Slate call executed inside `UE::Tasks::Launch`, `Async()`, `ParallelFor`, or `FRunnable::Run()`.
2. Any `AsyncTask(ENamedThreads::GameThread, ...)` capturing raw `[this]` instead of `TWeakObjectPtr` / `TWeakPtr` + `IsValid()`.
3. Any `FRunnableThread`, `FPipe`, or `FTSTicker` handle not stopped/removed in `EndPlay` / `Deinitialize` / destructor.
4. Any `Task.Wait()` on the Game Thread that can stall the frame or deadlock against a task waiting on the Game Thread.
5. Any shared container written from multiple threads without `FCriticalSection`, `TAtomic`, or `FPipe` serialization.

## 6. Verification
- Run `{{ paths.uak }} build` and multi-iteration stress automation tests (`{{ paths.uak }} test`) exercising rapid start/cancel/teardown and PIE exit cleanly with zero crashes, ensures, or thread-check failures in `{{ paths.uak }} logs --errors`.
