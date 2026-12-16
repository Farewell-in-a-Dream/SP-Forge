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
    TArray<FString> Images, Parameters, BackParameters;
    FString BackImage;
    FName Cached, BackCached, Loaded, Pick;
    bool SplitBase() const {return !BackImage.IsEmpty();}
    bool Palette() const {return Images.Num()>1;}
    FString Badge(int32 Index)const{return FString::Printf(TEXT("%d/%d"),Index+1,Images.Num());}
    FString Key, Title, FirstSlot;
    TArray<int32> Slots;
    FName Button, Request, Status, Held, Hidden, SaveField;
};
struct FSPRoute {
    TArray<FString> Peers,SlotNames,Materials;
    TArray<TPair<int32,int32>> Mirrors;
    int32 LODs=0,Original=0,First=INDEX_NONE;
};
struct FSPSettings {
    TArray<FSPRoute> Routes;
    int32 Local=INDEX_NONE;
    bool ReuseWidget=false;
    const FSPControl& LocalFirst()const{return Controls[Routes[Local].First];}
    FString Mesh, Post, PanelKey, Character, Host, Widget;
    TArray<FString> Peers,SlotNames;
    bool ReuseHost=false;
    TArray<FSPControl> Controls;
    TArray<TPair<int32,int32>> Mirrors;
    int32 LODs=0;
    bool HasColors() const {return Controls.ContainsByPredicate([](const auto& C){return C.Palette();});}
    FString Options() const {return FPackageName::GetLongPackagePath(Widget)+TEXT("/BP_SPOptions");}
    FString Helper() const {return FPackageName::GetLongPackagePath(Widget)+TEXT("/WBP_SPDisk");}
    FString SaveSlot() const {return FString::Printf(TEXT("SPForge_v2_%08X%08X"),FCrc::StrCrc32(*(FPackageName::GetLongPackagePath(Widget)+TEXT("/ABP_CloakHost"))),FCrc::StrCrc32(*Widget));}
    bool Load(){
        Controls.Reset(); FString Raw; TSharedPtr<FJsonObject> Doc;
        if(!FFileHelper::LoadFileToString(Raw,*(FPaths::ProjectDir()/TEXT("plan.json"))) ||
           !FJsonSerializer::Deserialize(TJsonReaderFactory<>::Create(Raw),Doc)||!Doc.IsValid())return false;
        Mesh=Doc->GetStringField(TEXT("package")); Post=Doc->GetStringField(TEXT("post"));
        PanelKey=Doc->GetStringField(TEXT("panel_key")); Character=Doc->GetStringField(TEXT("character"));
        Host=Doc->GetStringField(TEXT("namespace"))+TEXT("/ABP_CloakHost");
        FString Base=Doc->GetStringField(TEXT("namespace"));
        if(Doc->HasField(TEXT("widget_namespace")))Base=Doc->GetStringField(TEXT("widget_namespace"));
        Widget=Base+TEXT("/WBP_Cloak");
        ReuseHost=false;Doc->TryGetBoolField(TEXT("reuse_host"),ReuseHost);
        ReuseWidget=false;Doc->TryGetBoolField(TEXT("reuse_widget"),ReuseWidget);
        Routes.Reset();Local=INDEX_NONE;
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
            if(R.Peers.IsEmpty()||R.Peers.Num()>16||R.LODs<1||R.LODs>12)return false;
            if(R.Peers.Contains(Mesh)){if(Local!=INDEX_NONE)return false;Local=Routes.Num();}
            R.Original=Spec->GetIntegerField(TEXT("original_slots"));
            for(const auto& Slot:Spec->GetArrayField(TEXT("slots"))){
                R.SlotNames.Add(Slot->AsObject()->GetStringField(TEXT("slot")));
                R.Materials.Add(Slot->AsObject()->GetStringField(TEXT("material")));
            }
            if(R.Original<1 || R.Original>R.SlotNames.Num())return false;
            for(int32 I=R.Original;I<R.SlotNames.Num();++I){
                int32 Src=R.Materials.Find(R.Materials[I]);if(Src<0||Src>=R.Original)return false;
                R.Mirrors.Emplace(I,Src);
            }
            Routes.Add(MoveTemp(R));
        }
        if(Local==INDEX_NONE)return false;
        const auto& Here=Routes[Local];Peers=Here.Peers;SlotNames=Here.SlotNames;Mirrors=Here.Mirrors;LODs=Here.LODs;
        for(bool Color:{false,true})for(int32 J=0;J<Specs.Num();++J)for(const auto& Item:Specs[J]->GetArrayField(TEXT("controls"))){
            const auto& Row=Item->AsObject();FSPControl C;C.Route=J;
            auto& R=Routes[J];const int32 Original=R.Original;
            C.Key=Row->GetStringField(TEXT("key"));C.Title=Row->GetStringField(TEXT("label"));
            FString Kind;Row->TryGetStringField(TEXT("kind"),Kind);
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
                C.Slots.Add(Index);
            }
            if(C.Slots.IsEmpty())return false;
            if(R.First==INDEX_NONE)R.First=Controls.Num();
            C.FirstSlot=R.SlotNames[C.Slots[0]];
            const FString Id=FString::FromInt(Controls.Num());
            C.Button=FName(*(TEXT("PartButton_")+Id)); C.Request=FName(*(TEXT("bPartRequest_")+Id));
            C.Status=FName(*(TEXT("PartStatus_")+Id)); C.Held=FName(*(TEXT("bPartHeld_")+Id));
            C.Hidden=FName(*(TEXT("bSPHidden_")+Id));
            int Duplicate=0;for(const auto& Other:Controls)if(Other.Title==C.Title)++Duplicate;
            C.SaveField=FName(*FString::Printf(TEXT("Toggle_%08X_%d"),FCrc::StrCrc32(*C.Title),Duplicate));
            if(C.Palette()){
                C.Hidden=FName(*(TEXT("SPChoice_")+Id));C.Cached=FName(*(TEXT("SPTexture_")+Id));
                if(C.SplitBase())C.BackCached=FName(*(TEXT("SPBackTexture_")+Id));
                C.Loaded=FName(*(TEXT("SPLoaded_")+Id));C.Pick=FName(*(TEXT("SPPick_")+Id));
                const FString Identity=(J>0?R.Peers[0]+TEXT("|"):FString())+Row->GetStringField(TEXT("material"))+TEXT("|")+FString::Join(C.Images,TEXT("|"))+(C.SplitBase()?TEXT("|")+C.BackImage:FString());
                C.SaveField=FName(*FString::Printf(TEXT("Palette_%08X"),FCrc::StrCrc32(*Identity)));
            }
            Controls.Add(C);
        }
        for(const auto& R:Routes)if(R.First==INDEX_NONE)return false;
        return LODs>=1&&LODs<=12&&!Controls.IsEmpty()&&Controls.Num()<=32&&Host.StartsWith(TEXT("/Game/SPForge/"));
    }
};
inline FSPSettings& SPSettings(){static FSPSettings S;return S;}
