
import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom';
import Login from "./pages/auth/Login.tsx"
import Hello from "./pages/auth/Hello.tsx"
import AdminPanel from "./pages/dashboard/Admin/AdminPanel.tsx"
import AdminPrivacy from "./pages/dashboard/Admin/AdminPrivacy.tsx"
import Profile from "./pages/dashboard/Profile/Profile.tsx"
import { ProtectedRoute } from './components/ProtectedRoute.tsx';
import {AuthProvider} from './context/AuthContext.tsx';
import ProfileAPIKeys from './pages/dashboard/Profile/ProfileAPIKeys.tsx';
import ProfileSecurity from './pages/dashboard/Profile/ProfileSecurity.tsx';
import ProfileSettings from './pages/dashboard/Profile/ProfileSettings.tsx';
import ManageUsers from './pages/dashboard/Admin/ManageUsers.tsx';
import UserProfile from './pages/dashboard/Admin/UserProfile.tsx';
import UserSettings from './pages/dashboard/Admin/UserSettings.tsx';
import UserSecurity from './pages/dashboard/Admin/UserSecurity.tsx';
import UserAPIKeys from './pages/dashboard/Admin/UserAPIKeys.tsx';
import { Toaster } from "sonner";
import ForgotPassword from './pages/auth/ForgotPassword.tsx';
import ResetPassword from './pages/auth/ResetPassword.tsx';
import ActivateAccount from './pages/auth/ActivateAccount.tsx';
import Register from './pages/auth/Register.tsx';
import TasksPage from './pages/tasks/TasksPage.tsx';
import TaskWizard from './pages/tasks/TaskWizard.tsx';
import TaskExecutionPage from './pages/tasks/TaskExecutionPage.tsx';
import TaskReviewPage from './pages/tasks/TaskReviewPage.tsx';
import CampaignWizard from './pages/campaigns/CampaignWizard.tsx';
import NotificationInbox from './pages/notifications/NotificationInbox.tsx';
import AdminNotifications from './pages/dashboard/Admin/AdminNotifications.tsx';
import MyCampaignsPage from './pages/campaigns/MyCampaignsPage.tsx';
import CampaignDetailsPage from './pages/campaigns/CampaignDetailsPage.tsx';
import WorkerCampaignPage from './pages/campaigns/WorkerCampaignPage.tsx';
import MyTasksPage from './pages/tasks/MyTasksPage.tsx';
import TaskDetailsPage from './pages/tasks/TaskDetailsPage.tsx';
import AdminMonitoring from './pages/dashboard/Admin/AdminMonitoring.tsx';
import AdminRanking from './pages/dashboard/Admin/AdminRanking.tsx';
import AdminDisputes from './pages/dashboard/Admin/AdminDisputes.tsx';
import AdminDisputeReview from './pages/dashboard/Admin/AdminDisputeReview.tsx';
import WalletPage from './pages/finance/WalletPage.tsx';
import AssignmentsPage from './pages/assignments/AssignmentsPage.tsx';
import AuditorReviewQueuePage from './pages/tasks/AuditorReviewQueuePage.tsx';
import RoleLandingRedirect from './components/RoleLandingRedirect.tsx';
import ExportJobsPage from './pages/exports/ExportJobsPage.tsx';
const App = () => {
  return (
    <AuthProvider>
      <BrowserRouter>
        <Routes>

          <Route path="/" element={<Hello />} />
          <Route path="/login" element={<Login />} />
          <Route path="/forgot-password" element={<ForgotPassword />} />
          <Route path="/reset-password" element={<ResetPassword />} />
          <Route path="/activate" element={<ActivateAccount />} />
          <Route path="/register" element={<Register />} />
          
          <Route element={<ProtectedRoute />}>
            
            <Route path="/home" element={<RoleLandingRedirect />} />
            <Route path="/dashboard" element={<RoleLandingRedirect />} />
            <Route path="/tasks" element={<TasksPage />} />
            <Route path="/tasks/new" element={<TaskWizard />} />
            <Route path="/tasks/:taskId/execute" element={<TaskExecutionPage />} />
            <Route path="/assignments/:assignmentId/review" element={<TaskReviewPage />} />
            <Route path="/campaigns/new" element={<CampaignWizard />} />
            <Route path="/campaigns/mine" element={<MyCampaignsPage />} />
            <Route path="/campaigns/:campaignId" element={<CampaignDetailsPage />} />
            <Route path="/campaigns/:campaignId/worker" element={<WorkerCampaignPage />} />
            <Route path="/my-tasks" element={<MyTasksPage />} />
            <Route path="/tasks/:taskId/details" element={<TaskDetailsPage />} />
            <Route path="/notifications" element={<NotificationInbox />} />
            <Route path="/wallet" element={<WalletPage />} />
            <Route path="/exports" element={<ExportJobsPage />} />
            <Route path="/assignments" element={<AssignmentsPage />} />
            <Route path="/auditor/reviews" element={<AuditorReviewQueuePage />} />

            <Route path="/profile" element={<Profile />}>
              <Route index element={<Navigate to="settings" replace />} />
              <Route path="settings" element={<ProfileSettings />} />
              <Route path="security" element={<ProfileSecurity />} />
              <Route path="apikeys" element={<ProfileAPIKeys />} />
              <Route path="preferences" element={
                <div>
                  <h2 className="text-2xl font-bold mb-4">Preferences</h2>
                  <p className="text-gray-600">TODO - Future implementation</p>
                </div>
              } />
            </Route>

            <Route path="/admin" element={<AdminPanel />}>
              <Route index element={<Navigate to="manage_users" replace />} />
              <Route path="manage_users" element={<ManageUsers />} />
              <Route path="notifications" element={<AdminNotifications />} />
              <Route path="monitoring" element={<AdminMonitoring />} />
              <Route path="privacy" element={<AdminPrivacy />} />
              <Route path="ranking" element={<AdminRanking />} />
              <Route path="disputes" element={<AdminDisputes />} />
              <Route path="disputes/:assignmentId" element={<AdminDisputeReview />} />
            </Route>

            <Route path="/user" element={<UserProfile />}>
              <Route index element={<Navigate to="settings" replace />} />
              <Route path="settings/:id" element={<UserSettings />} />
              <Route path="security/:id" element={<UserSecurity />} />
              <Route path="apikeys/:id" element={<UserAPIKeys />} />
              <Route path="preferences/:id" element={
                <div>
                  <h2 className="text-2xl font-bold mb-4">Preferences</h2>
                  <p className="text-gray-600">TODO - Future implementation</p>
                </div>
              } />
            </Route>
            
          </Route>

          <Route path="*" element={<Navigate to="/login" replace />} />

        </Routes>
        <Toaster />
      </BrowserRouter>
    </AuthProvider>
  );
}

export default App;
