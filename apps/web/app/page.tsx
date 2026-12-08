import RobotViewer from "@/components/robot/RobotViewer";
import { RobotProfileProvider } from "@/components/robot/RobotProfileProvider";
import { FR5_PROFILE } from "@/lib/robot-config";
import StudioHeader from "@/components/studio/StudioHeader";

export default function Home() {
  return (
    <div className="studio">
      <StudioHeader />
      <main className="studio-main">
        <RobotProfileProvider profile={FR5_PROFILE}>
          <RobotViewer />
        </RobotProfileProvider>
      </main>
      <footer className="studio-status technical">
        <span>{FR5_PROFILE.modelName} · 6 DOF</span>
        <span>No physics</span>
        <span>No hardware</span>
      </footer>
    </div>
  );
}
