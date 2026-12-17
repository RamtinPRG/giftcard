import { Gift } from "lucide-react";

function App() {
  return (
    <main className="flex min-h-screen items-center
                     justify-center bg-slate-950 text-white">
      <div className="flex flex-col items-center text-center">
        <Gift className="mb-6 h-16 w-16 text-indigo-400" />

        <h1 className="text-5xl font-bold">
          GiftCard
        </h1>

        <p className="mt-4 text-slate-400">
          Digital gift card marketplace
        </p>

        <span className="mt-6 rounded-full bg-slate-800
                         px-4 py-2 text-sm text-slate-300">
          Development environment
        </span>
      </div>
    </main>
  );
}

export default App;
