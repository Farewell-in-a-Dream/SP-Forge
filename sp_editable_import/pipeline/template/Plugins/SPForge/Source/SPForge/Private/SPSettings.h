#pragma once
#include "CoreMinimal.h"
#include "Misc/PackageName.h"
#include "Dom/JsonObject.h"
#include "Serialization/JsonReader.h"
#include "Serialization/JsonSerializer.h"
#include "Misc/FileHelper.h"
#include "Misc/Paths.h"
// Display shortcuts retain Blender's labels; FKey uses One..Zero for the number row.
inline FString SPPhysical(FString Key){
    int32 P;if(Key.FindLastChar('+',P))Key=Key.Mid(P+1);
    static const TCHAR* Digits[]={TEXT("Zero"),TEXT("One"),TEXT("Two"),TEXT("Three"),TEXT("Four"),TEXT("Five"),TEXT("Six"),TEXT("Seven"),TEXT("Eight"),TEXT("Nine")};
    if(Key.Len()==1 && Key[0]>='0' && Key[0]<='9')return Digits[Key[0]-'0'];
    return Key;
}
inline bool SPHasMod(const FString& Key,const TCHAR* Mod){return Key.StartsWith(FString(Mod)+TEXT("+"));}
struct FSPControl {
    int32 Route=0;
    // Controls own one input edge, button and save field. Each binding has
    // its own mesh, parameter names, ordered image list and texture caches.
    TArray<int32> Members;
    TArray<TArray<int32>> Choices;
    TArray<FString> ChoiceNames;
    // For an input to be active, every ancestor must select this branch.
    TArray<TPair<FName,int32>> Parents;
    FName Caption;
    bool Outfit() const {return !Choices.IsEmpty();}
    bool Indexed() const {return Outfit() || Palette();}
    int32 Count() const {return Outfit()?Choices.Num():Images.Num();}
    FString Identity;
    TArray<FString> Images, Parameters, BackParameters;
    FString BackImage;
    FName Cached, BackCached, Loaded, Pick;
    bool SplitBase() const {return !BackImage.IsEmpty();}
    bool Palette() const {return Images.Num()>1;}
    FString Badge(int32 Index)const{return FString::Printf(TEXT("%d/%d"),Index+1,Count());}
    FString Key, Title, FirstSlot;
    TArray<int32> Slots;
    FName Button, Request, Status, Held, Hidden, SaveField;
};
inline FName SPMask(int Slot){return FName(*FString::Printf(TEXT("bSPSectionHidden_%d"),Slot));}
inline FName SPPeer(int Route){return FName(*FString::Printf(TEXT("SPIncomingMesh_%d"),Route));}
struct FSPRoute {
    FString HostClass, SharedControlsFrom;
    int32 SharedControlsRoute=INDEX_NONE;
    bool HasSharedControls() const {return !SharedControlsFrom.IsEmpty() || SharedControlsRoute!=INDEX_NONE;}
    TArray<FString> Peers,SlotNames,Materials;
    TArray<TPair<int32,int32>> Mirrors;
    // Extra sections which mirror the native visibility of another section.
    // Key is target material slot; Value is source native material slot.
    TMap<int32,int32> VisibilityFollowers;
    // A slot is hidden if any test fails. INDEX_NONE is a plain boolean toggle.
    TMap<int32,TArray<TPair<FName,int32>>> Visibility;
    FString ReferenceSlotName;
    int32 LODs=0,Original=0,Native=0,ReferenceSlotIndex=INDEX_NONE,First=INDEX_NONE;
};
struct FSPCollider {
    FName Driver;
    FVector RestCenter;
    float Radius=0.f;
};
struct FSPChain {
    TArray<FSPCollider> Spheres;
    float ContactRadius=0.f;
    FName Parent;
    TArray<FName> Bones;
    TArray<float> Lengths;
    float Damping,Stiffness,Gravity,Angle,Radius,Wind,Alpha;
    float Decay=0.f;
    float SolverDamping() const {
        return 1.f-FMath::Pow(10.f,-Decay);
    }
};

struct FSPSettings {
    TArray<FString> Followers;
    bool bFollowEntry=false;
    TArray<FSPChain> Dynamics;
    TArray<FSPRoute> Routes;
    int32 Local=INDEX_NONE;
    bool ReuseWidget=false;
    const FSPControl& FirstBinding(const FSPRoute& R)const{return Bindings[R.First];}
    const FSPControl& LocalFirst()const{return FirstBinding(Routes[Local]);}
    FString Mesh, Post, PanelKey, Character, Host, Widget;
    FString Background;
    float ImageOpacity=0.84f;
    static constexpr int32 PerPage=10;
    int32 Pages() const {return FMath::DivideAndRoundUp(Controls.Num(), PerPage);}
    FName PageKey(bool Next,int32 Page) const {
        return FName(*FString::Printf(TEXT("SP%sPage_%d"),Next?TEXT("Next"):TEXT("Prev"),Page));
    }
    TArray<FString> Peers,SlotNames;
    bool ReuseHost=false;
    TArray<FSPControl> Controls, Bindings;
    TArray<TPair<int32,int32>> Mirrors;
    int32 LODs=0;
    bool HasControls() const {return !Controls.IsEmpty();}
    bool HasDynamics() const {return !Dynamics.IsEmpty();}
    bool HasVisibilityFollowers() const {
        return Routes.ContainsByPredicate([](const FSPRoute& R){return !R.VisibilityFollowers.IsEmpty();});
    }
    bool HasOutfits() const {return Controls.ContainsByPredicate([](const auto& C){return C.Outfit();});}
    bool HasColors() const {return Controls.ContainsByPredicate([](const auto& C){return C.Palette();});}
    FString Options() const {return FPackageName::GetLongPackagePath(Widget)+TEXT("/BP_SPOptions");}
    FString Helper() const {return FPackageName::GetLongPackagePath(Widget)+TEXT("/WBP_SPDisk");}
    FString SaveSlot() const {return FString::Printf(TEXT("SPForge_v2_%08X%08X"),FCrc::StrCrc32(*(FPackageName::GetLongPackagePath(Widget)+TEXT("/ABP_CloakHost"))),FCrc::StrCrc32(*Widget));}
    bool Load(){
        Controls.Reset();Bindings.Reset(); FString Raw; TSharedPtr<FJsonObject> Doc;
        if(!FFileHelper::LoadFileToString(Raw,*(FPaths::ProjectDir()/TEXT("plan.json"))) ||
           !FJsonSerializer::Deserialize(TJsonReaderFactory<>::Create(Raw),Doc)||!Doc.IsValid())return false;
        Mesh=Doc->GetStringField(TEXT("package")); Post=Doc->GetStringField(TEXT("post"));
        PanelKey=Doc->GetStringField(TEXT("panel_key")); Character=Doc->GetStringField(TEXT("character"));
        Host=Doc->GetStringField(TEXT("namespace"))+TEXT("/ABP_CloakHost");
        FString Base=Doc->GetStringField(TEXT("namespace"));
        if(Doc->HasField(TEXT("widget_namespace")))Base=Doc->GetStringField(TEXT("widget_namespace"));
        Widget=Base+TEXT("/WBP_Cloak");
        Background.Reset();
        FString Image;
        if(Doc->TryGetStringField(TEXT("panel_image"),Image)){
            if(!Image.StartsWith(Base+TEXT("/T_SPPanel_"))||!FPackageName::IsValidLongPackageName(Image))return false;
            Background=Image+TEXT(".")+FPackageName::GetShortName(Image);
            ImageOpacity=FMath::Clamp(static_cast<float>(Doc->GetNumberField(TEXT("panel_opacity"))),0.f,1.f);
        }
        ReuseHost=false;Doc->TryGetBoolField(TEXT("reuse_host"),ReuseHost);
        ReuseWidget=false;Doc->TryGetBoolField(TEXT("reuse_widget"),ReuseWidget);
        Followers.Reset();Doc->TryGetStringArrayField(TEXT("follow_packages"),Followers);
        bFollowEntry=false;Doc->TryGetBoolField(TEXT("follow_entry"),bFollowEntry);
        if(bFollowEntry && Followers.IsEmpty()){
            Followers.Add(Doc->GetStringField(TEXT("namespace"))+TEXT("/ABP_SPFollowEntry"));
        }
        for(const FString& Path:Followers){
            if(!Path.StartsWith(TEXT("/Game/"))||!FPackageName::IsValidLongPackageName(Path))return false;
        }
        Dynamics.Reset();
        const TArray<TSharedPtr<FJsonValue>>* Chains=nullptr;
        if(Doc->TryGetArrayField(TEXT("physics_chains"),Chains)){
            TSet<FName> Added;
            for(const auto& Value:*Chains){
                const auto& Data=Value->AsObject();
                if(!Data->GetBoolField(TEXT("enabled")) || Data->GetNumberField(TEXT("alpha"))<=0.)continue;
                FSPChain& Chain=Dynamics.AddDefaulted_GetRef();
                Chain.Parent=FName(*Data->GetStringField(TEXT("parent")));
                for(const auto& Bone:Data->GetArrayField(TEXT("bones"))){
                    FName Name(*Bone->AsString());
                    if(Name.IsNone() || Added.Contains(Name))return false;
                    Added.Add(Name);Chain.Bones.Add(Name);
                }
                for(const auto& Length:Data->GetArrayField(TEXT("lengths_cm"))){
                    float L=static_cast<float>(Length->AsNumber());
                    if(!(L>0.f) || !FMath::IsFinite(L))return false;
                    Chain.Lengths.Add(L);
                }
                if(Chain.Bones.IsEmpty() || Chain.Bones.Num()!=Chain.Lengths.Num() || Chain.Parent.IsNone())return false;
                Chain.Damping=Data->GetNumberField(TEXT("damping"));
                Chain.Decay=Data->HasField(TEXT("damping_exponent")) ?
                    static_cast<float>(Data->GetNumberField(TEXT("damping_exponent"))) : 0.5f+3.2f*Chain.Damping;
                if(!FMath::IsFinite(Chain.Decay) || Chain.Decay<.5f || Chain.Decay>7.f)return false;
                Chain.Stiffness=Data->GetNumberField(TEXT("stiffness"));
                Chain.Gravity=Data->GetNumberField(TEXT("gravity"));
                Chain.Angle=Data->GetNumberField(TEXT("angle"));
                Chain.Radius=Data->GetNumberField(TEXT("radius"));
                Chain.Wind=Data->GetNumberField(TEXT("wind"));
                Chain.Alpha=Data->GetNumberField(TEXT("alpha"));
                const TArray<TSharedPtr<FJsonValue>>* Contacts=nullptr;
                if(Data->TryGetArrayField(TEXT("spheres"),Contacts)){
                    if(Contacts->Num()>8)return false;
                    Chain.ContactRadius=Data->GetNumberField(TEXT("contact_cm"));
                    if(!FMath::IsFinite(Chain.ContactRadius)||Chain.ContactRadius<0.f)return false;
                    for(const auto& Item:*Contacts){
                        const auto& Sphere=Item->AsObject();
                        auto& S=Chain.Spheres.AddDefaulted_GetRef();
                        S.Driver=FName(*Sphere->GetStringField(TEXT("bone")));
                        const auto& P=Sphere->GetArrayField(TEXT("center_cm"));
                        if(P.Num()!=3 || S.Driver.IsNone())return false;
                        S.RestCenter=FVector(P[0]->AsNumber(),P[1]->AsNumber(),P[2]->AsNumber());
                        S.Radius=Sphere->GetNumberField(TEXT("radius_cm"));
                        if(S.RestCenter.ContainsNaN()||!FMath::IsFinite(S.Radius)||S.Radius<=0.f)return false;
                    }
                }
            }
        }
        Routes.Reset();Local=INDEX_NONE;
        if(!Doc->HasField(TEXT("routes")) && !Doc->HasField(TEXT("slots")) && Doc->GetArrayField(TEXT("controls")).IsEmpty()){
            Widget=Base+TEXT("/WBP_SPMotion");
            return !Dynamics.IsEmpty() && Host.StartsWith(TEXT("/Game/SPForge/"));
        }
        TArray<TSharedPtr<FJsonObject>> Specs;
        if(Doc->HasField(TEXT("routes"))){
            for(const auto& Item:Doc->GetArrayField(TEXT("routes")))Specs.Add(Item->AsObject());
        }else Specs.Add(Doc);
        for(const auto& Spec:Specs){
            FSPRoute R;
            if(Spec==Doc){
                Spec->TryGetStringArrayField(TEXT("peer_meshes"),R.Peers);
                if(R.Peers.IsEmpty())R.Peers.Add(Mesh);
                R.LODs=Spec->GetArrayField(TEXT("screens")).Num();
            }else{
                if(!Spec->TryGetStringArrayField(TEXT("peers"),R.Peers))return false;
                R.LODs=Spec->GetIntegerField(TEXT("lods"));
            }
            FString Space;
            if(!Spec->TryGetStringField(TEXT("namespace"),Space)||!Space.StartsWith(TEXT("/Game/SPForge/")))return false;
            R.HostClass=Space+TEXT("/ABP_CloakHost.ABP_CloakHost_C");
            if(Spec->HasField(TEXT("shared_controls_from"))){
                const TSharedPtr<FJsonValue> SharedVal=Spec->TryGetField(TEXT("shared_controls_from"));
                if(SharedVal.IsValid() && SharedVal->Type==EJson::String){
                    R.SharedControlsFrom=SharedVal->AsString();
                }else if(SharedVal.IsValid() && SharedVal->Type==EJson::Number){
                    const double Num=SharedVal->AsNumber();
                    if(!FMath::IsFinite(Num)||Num<0.||Num>MAX_int32||FMath::FloorToDouble(Num)!=Num)return false;
                    R.SharedControlsRoute=static_cast<int32>(Num);
                }else if(SharedVal.IsValid() && SharedVal->Type!=EJson::Null){
                    return false;
                }
            }
            bool Passive=false;
            if(Spec->TryGetBoolField(TEXT("passive_palette"),Passive) && Passive)R.HostClass.Reset();
            if(R.Peers.IsEmpty()||R.Peers.Num()>16||R.LODs<1||R.LODs>12)return false;
            if(R.Peers.Contains(Mesh)){if(Local!=INDEX_NONE)return false;Local=Routes.Num();}
            R.Original=Spec->GetIntegerField(TEXT("original_slots"));
            R.Native=Spec->HasField(TEXT("native_slots"))?Spec->GetIntegerField(TEXT("native_slots")):
                (Doc->HasField(TEXT("native_slots"))?Doc->GetIntegerField(TEXT("native_slots")):R.Original);
            if(R.Native<1 || R.Native>R.Original)return false;
            for(const auto& Slot:Spec->GetArrayField(TEXT("slots"))){
                const auto& SlotData=Slot->AsObject();
                const int32 Index=R.SlotNames.Num();
                R.SlotNames.Add(SlotData->GetStringField(TEXT("slot")));
                R.Materials.Add(SlotData->GetStringField(TEXT("material")));
                bool bPlaceholder=false;SlotData->TryGetBoolField(TEXT("placeholder"),bPlaceholder);
                if(Index<R.Native && !bPlaceholder && R.ReferenceSlotIndex==INDEX_NONE){
                    R.ReferenceSlotIndex=Index;R.ReferenceSlotName=R.SlotNames[Index];
                }
            }
            if(R.Original<1 || R.Original>R.SlotNames.Num())return false;
            if(R.ReferenceSlotIndex==INDEX_NONE){R.ReferenceSlotIndex=0;R.ReferenceSlotName=R.SlotNames[0];}
            const TArray<TSharedPtr<FJsonValue>>* SyncList=nullptr;
            if(Spec->HasField(TEXT("visibility_sync"))){
                if(!Spec->TryGetArrayField(TEXT("visibility_sync"),SyncList))return false;
                for(const auto& Item:*SyncList){
                    if(!Item.IsValid()||Item->Type!=EJson::Object)return false;
                    const auto& Entry=Item->AsObject();
                    double TargetVal=-1.,SourceVal=-1.;
                    if(!Entry->TryGetNumberField(TEXT("slot"),TargetVal)||
                       !Entry->TryGetNumberField(TEXT("source"),SourceVal)||
                       !FMath::IsFinite(TargetVal)||!FMath::IsFinite(SourceVal)||
                       FMath::FloorToDouble(TargetVal)!=TargetVal||FMath::FloorToDouble(SourceVal)!=SourceVal)return false;
                    const int32 TargetIdx=static_cast<int32>(TargetVal);
                    const int32 SourceIdx=static_cast<int32>(SourceVal);
                    if(TargetIdx<R.Native||TargetIdx>=R.SlotNames.Num()||SourceIdx<0||SourceIdx>=R.Native||
                       TargetIdx==SourceIdx||R.VisibilityFollowers.Contains(TargetIdx))return false;
                    R.VisibilityFollowers.Add(TargetIdx,SourceIdx);
                }
            }
            for(int32 I=R.Original;I<R.SlotNames.Num();++I){
                if(R.VisibilityFollowers.Contains(I))continue;
                int32 Src=R.Materials.Find(R.Materials[I]);if(Src<0||Src>=R.Original)return false;
                R.Mirrors.Emplace(I,Src);
            }
            Routes.Add(MoveTemp(R));
        }
        for(int32 J=0;J<Routes.Num();++J){
            if(Routes[J].SharedControlsRoute!=INDEX_NONE &&
               (!Routes.IsValidIndex(Routes[J].SharedControlsRoute) || Routes[J].SharedControlsRoute==J))return false;
        }
        if(Local==INDEX_NONE)return false;
        if(Routes[Local].HostClass.IsEmpty())return false;
        const auto& Here=Routes[Local];Peers=Here.Peers;SlotNames=Here.SlotNames;Mirrors=Here.Mirrors;LODs=Here.LODs;
        for(bool Color:{false,true})for(int32 J=0;J<Specs.Num();++J)for(const auto& Item:Specs[J]->GetArrayField(TEXT("controls"))){
            const auto& Row=Item->AsObject();FSPControl C;C.Route=J;
            auto& R=Routes[J];const int32 Original=R.Original;
            C.Key=Row->GetStringField(TEXT("key"));C.Title=Row->GetStringField(TEXT("label"));
            FString Kind;Row->TryGetStringField(TEXT("kind"),Kind);
                if(R.HostClass.IsEmpty() && Kind!=TEXT("texture"))return false;
            if((Kind==TEXT("texture"))!=Color)continue;
            if(Color){
                if(!Row->TryGetStringArrayField(TEXT("images"),C.Images) || !C.Palette() ||
                   !Row->TryGetStringArrayField(TEXT("parameters"),C.Parameters) || C.Parameters.IsEmpty())return false;
                for(const auto& P:C.Images)if(!P.StartsWith(TEXT("/Game/"))||!FPackageName::IsValidLongPackageName(P))return false;
                if(Row->HasField(TEXT("back_original")) || Row->HasField(TEXT("back_parameters"))){
                    if(!Row->TryGetStringField(TEXT("back_original"),C.BackImage) ||
                       !C.BackImage.StartsWith(TEXT("/Game/")) || !FPackageName::IsValidLongPackageName(C.BackImage) ||
                       !Row->TryGetStringArrayField(TEXT("back_parameters"),C.BackParameters) ||
                       !C.BackParameters.Contains(TEXT("BaseMap_Backface")) || C.BackParameters.Contains(TEXT("BaseMap")))return false;
                    for(const auto& P:C.BackParameters)if(!C.Parameters.Contains(P))return false;
                }
            }else if(HasColors())return false;
            for(const auto& S:Row->GetArrayField(TEXT("slots"))){
                int32 Index=(int32)S->AsNumber();if(!R.Materials.IsValidIndex(Index))return false;
                if(C.Palette()){
                    if(Index>=Original||R.Materials[Index]!=Row->GetStringField(TEXT("material")))return false;
                }else if(Index<Original)return false;
                if(C.Slots.Contains(Index))return false;
                C.Slots.Add(Index);
            }
            if(C.Slots.IsEmpty())return false;
            if(Kind==TEXT("outfit")){
                TSet<int32> Used;
                const auto& Options=Row->GetArrayField(TEXT("choices"));
                for(const auto& Value:Options){
                    const auto& Option=Value->AsObject();
                    C.ChoiceNames.Add(Option->GetStringField(TEXT("label")));
                    auto& Slots=C.Choices.AddDefaulted_GetRef();
                    for(const auto& S:Option->GetArrayField(TEXT("slots"))){
                        int32 Slot=S->AsNumber();
                        if(!C.Slots.Contains(Slot)||Used.Contains(Slot))return false;
                        Used.Add(Slot);Slots.Add(Slot);
                    }
                    // The last choice may hide every section controlled by this switch.
                    if(Slots.IsEmpty() && C.Choices.Num()!=Options.Num())return false;
                }
                if(Used.Num()!=C.Slots.Num()||C.Count()<2)return false;
            }else if(!Color&&!Kind.IsEmpty()&&Kind!=TEXT("toggle"))return false;
            if(C.Key.IsEmpty() || C.Key==PanelKey)return false;
            const int32 Existing=Controls.IndexOfByPredicate([&](const auto& Other){return C.Key==Other.Key;});
            const bool bMatchesSharedSource=Existing!=INDEX_NONE && (
                (!R.SharedControlsFrom.IsEmpty() && Routes[Controls[Existing].Route].Peers.Contains(R.SharedControlsFrom)) ||
                (R.SharedControlsRoute!=INDEX_NONE && Controls[Existing].Route==R.SharedControlsRoute));
            const bool bSharedMirror=bMatchesSharedSource
                && (Controls[Existing].Palette()==Color)
                && (Controls[Existing].Outfit()==C.Outfit())
                && (Controls[Existing].Count()==C.Count());
            if(Existing!=INDEX_NONE && !bSharedMirror && (!Color || Controls[Existing].Route!=J || !Controls[Existing].Palette() ||
                    Controls[Existing].Images.Num()!=C.Images.Num()))return false;
            if(R.First==INDEX_NONE)R.First=Bindings.Num();
            C.FirstSlot=R.SlotNames[C.Slots[0]];
            const FString Id=FString::FromInt(Existing==INDEX_NONE?Controls.Num():Existing);
            C.Button=FName(*(TEXT("PartButton_")+Id)); C.Request=FName(*(TEXT("bPartRequest_")+Id));
            C.Status=FName(*(TEXT("PartStatus_")+Id)); C.Held=FName(*(TEXT("bPartHeld_")+Id));
            C.Hidden=FName(*(TEXT("bSPHidden_")+Id));
            if(Color){
                const FString CacheId=FString::FromInt(Bindings.Num());
                C.Hidden=FName(*(TEXT("SPChoice_")+Id));C.Cached=FName(*(TEXT("SPTexture_")+CacheId));
                if(C.SplitBase())C.BackCached=FName(*(TEXT("SPBackTexture_")+CacheId));
                C.Loaded=FName(*(TEXT("SPLoaded_")+Id));C.Pick=FName(*(TEXT("SPPick_")+Id));
                C.Identity=(J>0?R.Peers[0]+TEXT("|"):FString())+Row->GetStringField(TEXT("material"))+TEXT("|")+FString::Join(C.Images,TEXT("|"))+(C.SplitBase()?TEXT("|")+C.BackImage:FString());
            }else if(C.Outfit()){
                C.Hidden=FName(*(TEXT("SPOutfit_")+Id));C.Caption=FName(*(TEXT("Title_")+Id));
                if(bSharedMirror){
                    C.SaveField=Controls[Existing].SaveField;
                }else{
                    const FString Identity=R.Peers[0]+TEXT("|")+C.Key+TEXT("|")+C.Title+TEXT("|")+FString::Join(C.ChoiceNames,TEXT("|"));
                    C.SaveField=FName(*FString::Printf(TEXT("Outfit_%08X"),FCrc::StrCrc32(*Identity)));
                }
            }else{
                if(bSharedMirror){
                    C.SaveField=Controls[Existing].SaveField;
                }else{
                    int Duplicate=0;for(const auto& Other:Controls)if(Other.Title==C.Title)++Duplicate;
                    C.SaveField=FName(*FString::Printf(TEXT("Toggle_%08X_%d"),FCrc::StrCrc32(*C.Title),Duplicate));
                }
            }
            const int32 Group=Existing==INDEX_NONE?Controls.Add(C):Existing;
            Controls[Group].Members.Add(Bindings.Add(MoveTemp(C)));
        }
        // Keep the single-instance identity unchanged. Reordering a list or
        // changing a group's membership starts that group on its originals.
        for(auto& C:Controls)if(C.Palette()){
            TArray<FString> Parts;
            for(int32 I:C.Members)if(!Routes[Bindings[I].Route].HasSharedControls())Parts.Add(Bindings[I].Identity);
            if(Parts.IsEmpty())for(int32 I:C.Members)Parts.Add(Bindings[I].Identity);
            Parts.Sort();
            const FString Identity=FString::Join(Parts,TEXT("||"));
            C.SaveField=FName(*FString::Printf(TEXT("Palette_%08X"),FCrc::StrCrc32(*Identity)));
            for(int32 I:C.Members)Bindings[I].SaveField=C.SaveField;
        }
        // Compile the hierarchy once. The widget and animation host must make
        // the same decision and issue at most one visibility write per slot/LOD.
        for(auto& C:Controls)if(!C.Palette()){
            auto& R=Routes[C.Route];
            for(const auto& Parent:Controls){
                if(&Parent==&C || Parent.Route!=C.Route || !Parent.Outfit())continue;
                const bool Overlaps=C.Slots.ContainsByPredicate([&](int Slot){return Parent.Slots.Contains(Slot);});
                if(!Overlaps)continue;
                if(C.Outfit() && Parent.Slots.Num()<C.Slots.Num())continue;
                // A group containing only a nested selector can cover exactly
                // the same slots as its child. The compiler emits parents first.
                if(C.Outfit() && Parent.Slots.Num()==C.Slots.Num() && (&Parent > &C))continue;
                const int32 Option=Parent.Choices.IndexOfByPredicate([&](const auto& Group){
                    return !C.Slots.ContainsByPredicate([&](int Slot){return !Group.Contains(Slot);});
                });
                if(Option==INDEX_NONE)return false;
                C.Parents.Emplace(Parent.Hidden,Option);
            }
            for(int Slot:C.Slots){
                auto& Tests=R.Visibility.FindOrAdd(Slot);
                const int32 Option=C.Choices.IndexOfByPredicate([&](const auto& Group){return Group.Contains(Slot);});
                if(!C.Outfit() && Tests.ContainsByPredicate([](const auto& Item){return Item.Value==INDEX_NONE;}))return false;
                Tests.Emplace(C.Hidden,Option);
            }
            for(int32 BIdx:C.Members){
                const auto& B=Bindings[BIdx];
                if(B.Route==C.Route)continue;
                auto& BR=Routes[B.Route];
                for(int Slot:B.Slots){
                    auto& Tests=BR.Visibility.FindOrAdd(Slot);
                    const int32 Option=B.Choices.IndexOfByPredicate([&](const auto& Group){return Group.Contains(Slot);});
                    if(!B.Outfit() && Tests.ContainsByPredicate([](const auto& Item){return Item.Value==INDEX_NONE;}))return false;
                    Tests.Emplace(C.Hidden,Option);
                }
            }
        }
        for(const auto& R:Routes){
            if(HasControls() && R.First==INDEX_NONE)return false;
            for(const auto& Pair:R.Mirrors)if(!R.Visibility.Contains(Pair.Key))return false;
            for(const auto& Pair:R.VisibilityFollowers)if(R.Visibility.Contains(Pair.Key))return false;
            if(R.Visibility.Num()!=R.Mirrors.Num())return false;
        }
        if(!HasControls() && (HasVisibilityFollowers() || HasDynamics())){
            Widget=Base+TEXT("/WBP_SPMotion");
        }
        return LODs>=1 && LODs<=12 && (HasControls() || HasVisibilityFollowers() || HasDynamics()) && Host.StartsWith(TEXT("/Game/SPForge/"));
    }
};
inline FSPSettings& SPSettings(){static FSPSettings S;return S;}
