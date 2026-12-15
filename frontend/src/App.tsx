import { motion } from "framer-motion";
import { ShieldCheck, MessageSquare, Activity } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

export function App() {
  return (
    <div className="min-h-screen bg-background px-6 py-12">
      <motion.div
        initial={{ opacity: 0, y: 12 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.35 }}
        className="mx-auto max-w-3xl space-y-6"
      >
        <header className="space-y-2">
          <div className="inline-flex items-center gap-2 rounded-full bg-secondary px-3 py-1 text-xs font-medium text-secondary-foreground">
            <ShieldCheck className="h-4 w-4 text-primary" />
            Phase 1 Foundation Ready
          </div>
          <h1 className="text-3xl font-bold tracking-tight">Complain Solver</h1>
          <p className="text-muted-foreground">
            Agentic Grievance Redressal Portal (English / Hindi / Marathi) with Policy Guardrails,
            ChromaDB Case Memory, and Langfuse Observability.
          </p>
        </header>

        <div className="grid gap-4 md:grid-cols-2">
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-base">
                <MessageSquare className="h-4 w-4 text-primary" />
                Citizen Intake Portal
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-3 text-sm text-muted-foreground">
              <p>Conversational text &amp; voice complaint submission and live status tracking.</p>
              <Button variant="default" size="sm" disabled>
                Coming in Phase 3
              </Button>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-base">
                <Activity className="h-4 w-4 text-primary" />
                Officer &amp; Admin Queue
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-3 text-sm text-muted-foreground">
              <p>Policy-gated triage, duplicate incident grouping, and SLA breach alerts.</p>
              <Button variant="outline" size="sm" disabled>
                Coming in Phase 3
              </Button>
            </CardContent>
          </Card>
        </div>
      </motion.div>
    </div>
  );
}

export default App;
