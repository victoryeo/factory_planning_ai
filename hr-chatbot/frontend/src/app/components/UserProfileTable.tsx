import { UserIntf } from "@/types/user";

interface UserProfileTableProps {
  userInfo: UserIntf;
  onLogout: () => void;
}

export default function UserProfileTable({ userInfo, onLogout }: UserProfileTableProps) {
  return (
    <div className="overflow-hidden bg-white shadow sm:rounded-lg">
      <table className="min-w-0">
        <tbody>
          <tr>  
            <th className="px-3 py-1 text-xs font-semibold text-gray-600">Name</th>
            <th className="px-3 py-1 text-xs font-semibold text-gray-600">Id</th>
            <th className="px-3 py-1 text-xs font-semibold text-gray-600">Avatar</th>
            <th className="px-3 py-1 text-xs font-semibold text-gray-600">Action</th>
          </tr>
          <tr>
            <td className="px-3 py-1 text-xs font-medium text-gray-700 bg-gray-100 rounded-tl-lg">
              <div className="font-medium text-gray-900 leading-4">
                  {userInfo.name || 'User'}
              </div>
            </td>
            <td className="px-3 py-1 text-xs font-medium text-gray-700 bg-gray-100 rounded-tl-lg">
              <div className="font-medium text-gray-900 leading-4">
                  {userInfo.id || 'NA'}
              </div>
            </td>            
            <td className="px-3 py-1">
              <div className="flex items-center gap-2 font-medium text-gray-900">
                {userInfo.picture ? (
                  <img
                    src={userInfo.picture}
                    alt="Profile"
                    className="rounded-full"
                    style={{ width: '20px', height: '20px' }}
                    onError={(e) => {
                      console.error('Error loading image:', userInfo.picture, e);
                      const target = e.target as HTMLImageElement;
                      target.style.display = 'none';
                    }}
                  />
                ) : (
                  <div className="text-[11px] text-red-500 leading-4">No picture</div>
                )}
              </div>
            </td>
            <td className="px-3 py-1 rounded-tr-lg">
              <div className="font-medium text-gray-900">
                <button
                  onClick={onLogout}
                  className="inline-flex items-center px-2 py-1 border border-transparent text-[11px] font-medium rounded-md text-white bg-red-600 hover:bg-red-700 focus:outline-none focus:ring-2 focus:ring-offset-2 focus:ring-red-500 transition-colors"
                >
                  Sign out
                </button>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  );
}
